"""These tests use a fake model: no key, no network."""

import re
import zlib
from pathlib import Path

import pytest

from doc_impact.data import Question, load_chunks, load_labels, load_questions, split_document
from doc_impact.evaluate import score
from doc_impact.graph import analyse
from doc_impact.llm import DIMENSIONS, LLM, DailyQuotaExhausted, wait_for_quota

DATA = Path(__file__).parent.parent / "data"

RETURNS = "# Returns\n\n## Return window\nReturn items within {} days.\n\n## Label\nThe label is free.\n"
GIFTS = "# Gifts\n\n## Returning a gift\nReturn a gift within 30 days.\n"
QUESTIONS = [
    Question("q1", "Return items how many days?", (r"\b30\b",)),
    Question("q2", "Return a gift how many days?", (r"\b30\b",)),
    Question("q3", "Is the label free?", ("free",)),
]


class FakeGemini:
    """Embeds by counting words, answers with the first section, flags any section that says '30 days'."""

    def __init__(self):
        self.prompts = []

    def embed(self, text):
        vector = [0.001] * DIMENSIONS
        for word in re.findall(r"[a-z]+", text.split(":", 2)[-1].lower()):
            vector[zlib.crc32(word.encode()) % DIMENSIONS] += 1
        return vector

    def generate(self, prompt, schema):
        self.prompts.append(prompt)
        if schema is None:
            return re.search(r"Information:\n\[.*?\]\n(.*)", prompt).group(1)
        if schema.__name__ == "Contradictions":
            sections = re.findall(r"^(\d+)\. \[.*?\]\n(.*)", prompt, re.MULTILINE)
            found = [{"section": int(n), "quote": t, "reason": "old window"} for n, t in sections if "30 days" in t]
            return schema(outdated=found if "14" in prompt else []).model_dump_json()
        return schema(repeats_outdated_information="30" in prompt.split("It answered:")[1]).model_dump_json()


@pytest.fixture(autouse=True)
def one_chunk_per_question(monkeypatch):
    monkeypatch.setattr("doc_impact.rag.TOP_K", 1)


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
    rows = [{"expected": {"q1": "BROKEN", "q2": "STALE"}, "tool": {"q1": "BROKEN", "q9": "STALE"}, "tool_calls": 4}]
    s = score(rows, "tool")
    assert (s["found"], s["false_alarms"], s["precision"], s["recall"]) == (1, 1, 0.5, 0.5)


def test_dataset_is_consistent():
    ids = {q.id for q in load_questions(DATA / "questions.json")}
    docs = {p.name for p in (DATA / "docs").glob("*.md")}
    assert len(ids) == 30 and len(docs) == 8
    changes = [p for p in (DATA / "changes").iterdir() if p.is_dir()]
    assert len(changes) == 5
    for change in changes:
        labels = load_labels(change)
        assert set(labels["broken"] + labels["stale"]) <= ids
        assert not set(labels["broken"]) & set(labels["stale"])
        assert set(labels["outdated_docs"]) <= docs
        old, new = load_chunks(DATA / "docs"), load_chunks(DATA / "docs", change)
        assert len(set(new) - set(old)) == 1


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
