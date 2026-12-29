"""These tests use a fake model: no key, no network."""

from pathlib import Path

import pytest
from fakes import GIFTS, QUESTIONS, RETURNS, FakeGemini

from doc_impact.data import Question, load_chunks, load_labels, load_questions, split_document
from doc_impact.evaluate import score
from doc_impact.graph import analyse, diff_chunks
from doc_impact.llm import LLM, DailyQuotaExhausted, wait_for_quota

DATA = Path(__file__).parent.parent / "data"

def run(tmp_path, days, questions=QUESTIONS):
    old = split_document("returns.md", RETURNS.format(30)) + split_document("gifts.md", GIFTS)
    new = split_document("returns.md", RETURNS.format(days)) + split_document("gifts.md", GIFTS)
    fake = FakeGemini()
    return analyse(old, new, questions, LLM(tmp_path / "rec.json", lambda: fake)), fake


def test_finds_broken_and_stale_answers(tmp_path):
    state, _ = run(tmp_path, 14)
    assert {r["id"]: r["status"] for r in state["results"]} == {"q1": "BROKEN", "q2": "STALE"}
    assert state["results"][1]["source"] == "gifts.md"


def test_reported_calls_match_the_calls_made(tmp_path):
    state, fake = run(tmp_path, 14)
    # 1 contradiction search + (new answer, old answer) for q1 + (answer, stale check) for q2
    assert state["llm_calls"] == len(fake.prompts) == 5


def test_no_change_costs_nothing(tmp_path):
    state, fake = run(tmp_path, 30)
    assert state["results"] == [] and fake.prompts == []


def test_a_test_that_already_failed_is_not_blamed_on_the_change(tmp_path):
    state, _ = run(tmp_path, 14, [Question("q1", "Return items how many days?", ("99",))])
    assert state["results"][0]["status"] == "ALREADY FAILING"


def test_deleted_section_is_part_of_the_diff(tmp_path):
    old = split_document("returns.md", RETURNS.format(30)) + split_document("gifts.md", GIFTS)
    new = [c for c in old if c.id != "returns.md#Return window"]
    state = analyse(old, new, QUESTIONS, LLM(tmp_path / "rec.json", FakeGemini))
    assert state["diff"] == [(old[0], None)]


def test_recordings_replay_without_a_backend_and_trials_are_independent(tmp_path):
    path = tmp_path / "rec.json"
    prompt = "Information:\n[A]\nhello"
    assert LLM(path, FakeGemini).text(prompt) == "hello"
    assert LLM(path).text(prompt) == "hello"
    with pytest.raises(RuntimeError, match="not recorded"):
        LLM(path, trial=1).text(prompt)


def test_score():
    rows = [{"expected": ["q1", "q2"], "tool": {"q1": "BROKEN", "q9": "STALE"}, "tool_calls": 4}]
    s = score(rows, "tool")
    assert (s["found"], s["false_alarms"], s["precision"], s["recall"]) == (1, 1, 0.5, 0.5)


def test_dataset_is_consistent():
    ids = {q.id for q in load_questions(DATA / "questions.json")}
    docs = {p.name for p in (DATA / "docs").glob("*.md")}
    assert len(ids) == 100 and len(docs) == 20
    changes = [p for p in (DATA / "changes").iterdir() if p.is_dir()]
    assert len(changes) == 15
    for change in changes:
        labels = load_labels(change)
        assert set(labels["affected"]) <= ids
        assert set(labels["outdated_docs"]) <= docs
        assert len(diff_chunks(load_chunks(DATA / "docs"), load_chunks(DATA / "docs", change))) == 1


def test_waits_for_the_minute_quota_but_not_for_the_daily_one():
    replies = iter([RuntimeError("429 'quotaId': 'PerMinute' retry in 3.5s"), "ok"])
    waits = []

    def call():
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    assert wait_for_quota(call, sleep=waits.append) == "ok" and waits == [4.5]

    def daily():
        raise RuntimeError("429 'quotaId': 'RequestsPerDay'")

    with pytest.raises(DailyQuotaExhausted):
        wait_for_quota(daily, sleep=waits.append)


@pytest.mark.parametrize("text", ["# T\n\n## A\nx\n\n## A\ny\n", "# T\n\nintro\n\n## A\nx\n", "# T\n"])
def test_documents_whose_changes_could_be_missed_are_refused(text):
    with pytest.raises(ValueError):
        split_document("t.md", text)


def test_two_processes_keep_each_others_recordings(tmp_path):
    path = tmp_path / "rec.json"
    first, second = LLM(path, FakeGemini), LLM(path, FakeGemini)
    prompts = [f"Information:\n[A]\n{word}" for word in ("one", "two")]
    first.text(prompts[0])
    second.text(prompts[1])
    assert [LLM(path).text(p) for p in prompts] == ["one", "two"]
