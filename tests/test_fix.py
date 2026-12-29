"""The fix workflow with a fake model: no key, no network."""

import sqlite3

import pytest
from fakes import GIFTS, QUESTIONS, RETURNS, FakeGemini
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from doc_impact.data import replace_section
from doc_impact.fix import MAX_ROUNDS, FolderPublisher, build_fix_graph, start_state
from doc_impact.llm import LLM

CONFIG = {"configurable": {"thread_id": "t"}}


class FakeFixer(FakeGemini):
    """Also proposes fixes. `bad_rounds` first attempts leave the old number in the document."""

    def __init__(self, bad_rounds=0, expectation_changed=True):
        super().__init__()
        self.bad_rounds = bad_rounds
        self.expectation_changed = expectation_changed

    def generate(self, prompt, schema):
        name = schema.__name__ if schema else ""
        if name == "SectionRewrite":
            self.prompts.append(prompt)
            self.bad_rounds -= 1
            days = 30 if self.bad_rounds >= 0 else 14
            return schema(body=f"Return a gift within {days} days.").model_dump_json()
        if name == "NewExpectation":
            self.prompts.append(prompt)
            changed = self.expectation_changed
            return schema(
                expectation_changed=changed, expected=[r"\b14\b"] if changed else [r"\b30\b"], reason="14 days now"
            ).model_dump_json()
        return super().generate(prompt, schema)


@pytest.fixture
def workflow(tmp_path):
    db_path = tmp_path / "checkpoints.sqlite"

    def make(fake):
        db = sqlite3.connect(db_path, check_same_thread=False)
        llm = LLM(tmp_path / "rec.json", lambda: fake)
        return build_fix_graph(llm, FolderPublisher(tmp_path / "out"), SqliteSaver(db))

    return make


def begin(graph):
    old = {"returns.md": RETURNS.format(30), "gifts.md": GIFTS}
    state = start_state("change", old, old | {"returns.md": RETURNS.format(14)}, QUESTIONS)
    return graph.invoke(state, CONFIG, version="v2")


def test_stops_for_approval_and_writes_nothing(workflow, tmp_path):
    result = begin(workflow(FakeFixer()))
    assert result.value["affected"] == {"q1": "BROKEN", "q2": "STALE"}
    assert list(result.value["doc_fixes"]) == ["gifts.md#Returning a gift"]
    assert sorted(result.value["test_updates"]) == ["q1", "q2"]
    assert result.value["problems"] == {} and result.value["rounds"] == 1
    assert "30" in result.interrupts[0].value["summary"]
    assert not (tmp_path / "out").exists()


def test_another_process_can_approve_everything(workflow, tmp_path):
    begin(workflow(FakeFixer()))
    final = workflow(FakeFixer()).invoke(Command(resume="all"), CONFIG)
    assert final["still_red"] == []
    assert "14 days" in (tmp_path / "out/change/docs/gifts.md").read_text("utf-8")
    assert r"\\b14\\b" in (tmp_path / "out/change/questions.json").read_text("utf-8")


def test_approving_only_documents_leaves_the_tests_red(workflow, tmp_path):
    graph = workflow(FakeFixer())
    begin(graph)
    final = graph.invoke(Command(resume="docs"), CONFIG)
    assert final["still_red"] == ["q1", "q2"]
    assert not (tmp_path / "out/change/questions.json").exists()


@pytest.mark.parametrize("decision", ["reject", "anything else"])
def test_rejecting_writes_nothing(workflow, tmp_path, decision):
    graph = workflow(FakeFixer())
    begin(graph)
    assert graph.invoke(Command(resume=decision), CONFIG)["decision"] == "reject"
    assert not (tmp_path / "out").exists()


def test_a_bad_fix_is_retried(workflow):
    result = begin(workflow(FakeFixer(bad_rounds=1)))
    assert result.value["rounds"] == 2 and result.value["problems"] == {}


def test_gives_up_after_the_limit_and_says_so(workflow):
    result = begin(workflow(FakeFixer(bad_rounds=99)))
    assert result.value["rounds"] == MAX_ROUNDS
    assert "## Not solved" in result.interrupts[0].value["summary"]


def test_an_unexplained_failure_is_not_hidden_by_changing_the_test(workflow):
    result = begin(workflow(FakeFixer(expectation_changed=False)))
    assert result.value["test_updates"] == {}
    assert "q1" in result.value["problems"]


def test_replace_section_only_touches_that_section():
    text = RETURNS.format(30)
    assert replace_section(text, "Return window", "Return items within 14 days.") == RETURNS.format(14)
    with pytest.raises(ValueError):
        replace_section(text, "Missing", "x")


def test_a_later_approval_does_not_keep_files_from_an_earlier_one(workflow, tmp_path):
    for decision, has_questions in (("all", True), ("docs", False)):
        graph = workflow(FakeFixer())
        begin(graph)
        graph.invoke(Command(resume=decision), CONFIG)
        assert (tmp_path / "out/change/questions.json").exists() == has_questions
