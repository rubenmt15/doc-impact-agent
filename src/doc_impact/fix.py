"""The LangGraph workflow that proposes fixes, checks them and waits for a person.

detect - propose_doc_fixes - propose_test_updates - verify -+- approve - publish
              ^                                             |
              +------------- problems (max 3 rounds) -------+

Document fixes and test updates are separate proposals. A test update is written from the
documentation, never from the chatbot's answer, so a wrong answer cannot approve itself.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Literal, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from .data import Question, dump_questions, replace_section, split_docs
from .graph import analyse, describe, diff_chunks, find_outdated
from .llm import LLM
from .rag import answer, make_index, retrieve_all

MAX_ROUNDS = 3

DOC_FIX_PROMPT = """A company changed one section of its documentation and another section is now outdated.

The change:
{change}

Outdated section: {title}
{text}

Why it is outdated: {reasons}

Rewrite the outdated section so that it agrees with the change.
Change as few words as possible. Keep every other fact exactly as it is. Return only the body, without the heading.{feedback}"""

TEST_UPDATE_PROMPT = """These sections of a company's documentation changed:

{change}

This automatic test checks a chatbot that answers from the documentation:
Question: {question}
The answer must match all of these regular expressions (case insensitive): {expected}

According to the new documentation, does the correct answer change so that these expressions are wrong?
If so, write the new expressions in the same style: short, one per fact, matching only the key fact.
Answers to yes/no questions always start with "Yes" or "No", so use ^yes\\b or ^no\\b for them.
If the expressions are still right, return them unchanged."""


class SectionRewrite(BaseModel):
    body: str = Field(description="The corrected body of the section")


class NewExpectation(BaseModel):
    expectation_changed: bool
    expected: list[str]
    reason: str = Field(description="The new fact that justifies this, in one short sentence")


class DocFix(TypedDict):
    before: str
    after: str
    reason: str


class TestUpdate(TypedDict):
    question: str
    before: list[str]
    after: list[str]
    reason: str


class FixState(TypedDict, total=False):
    # Only plain dicts and lists: a checkpoint has to be readable by another process.
    change: str
    old_docs: dict[str, str]
    new_docs: dict[str, str]
    questions: list[dict]
    affected: dict[str, str]  # question id -> status found by the detection graph
    outdated: list[dict]
    doc_fixes: dict[str, DocFix]  # chunk id -> fix
    test_updates: dict[str, TestUpdate]  # question id -> update
    problems: dict[str, str]  # chunk or question id -> what is still wrong
    answers: dict[str, str]
    rounds: int
    decision: str
    published: str
    still_red: list[str]


class Publisher(Protocol):
    def publish(self, change: str, files: dict[str, str], originals: dict[str, str], summary: str) -> str:
        """`originals` has the text each file had when the change was analysed."""
        ...


class FolderPublisher:
    """Writes the approved files to a folder. Running it twice leaves the same result."""

    def __init__(self, folder: Path):
        self.folder = folder

    def publish(self, change, files, originals, summary):
        target = self.folder / change
        for old in [*target.glob("docs/*.md"), target / "questions.json"]:
            old.unlink(missing_ok=True)  # left by an earlier approval of the same change
        for name, text in (files | {"SUMMARY.md": summary}).items():
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8", newline="\n")
        return str(target)


def load(state: FixState) -> list[Question]:
    return [Question(q["id"], q["question"], tuple(q["expected"])) for q in state["questions"]]


def fixed_docs(state: FixState) -> dict[str, str]:
    docs = dict(state["new_docs"])
    for chunk_id, fix in state.get("doc_fixes", {}).items():
        name, heading = chunk_id.split("#", 1)
        docs[name] = replace_section(docs[name], heading, fix["after"])
    return docs


def updated_questions(state: FixState) -> list[Question]:
    updates = state.get("test_updates", {})
    return [replace(q, expected=tuple(updates[q.id]["after"])) if q.id in updates else q for q in load(state)]


def feedback(state: FixState, key: str) -> str:
    problem = state.get("problems", {}).get(key)
    return f"\n\nAttempt {state['rounds'] + 1}. The previous attempt was wrong: {problem}" if problem else ""


def valid(patterns: list[str]) -> bool:
    try:
        return bool(patterns) and all(p.strip() and re.compile(p) for p in patterns)
    except re.error:
        return False


def summary(state: FixState, with_tests: bool = True) -> str:
    lines = [f"# Fixes for `{state['change']}`", "", "## Documents", ""]
    for chunk_id, fix in state["doc_fixes"].items():
        lines += [f"**{chunk_id}** ({fix['reason']})", "", f"- Before: {fix['before']}", f"- After: {fix['after']}", ""]
    if not state["doc_fixes"]:
        lines += ["No other document needs a fix.", ""]
    if with_tests and state["test_updates"]:
        lines += ["## Expected answers", ""]
        for i, u in state["test_updates"].items():
            lines.append(f"- **{i}** {u['question']} `{u['before']}` -> `{u['after']}` ({u['reason']})")
        lines.append("")
    if state["problems"]:
        lines += ["## Not solved", ""] + [f"- **{k}**: {v}" for k, v in state["problems"].items()] + [""]
    return "\n".join(lines)


def build_fix_graph(llm: LLM, publisher: Publisher, checkpointer):
    def contexts(docs: dict[str, str], questions: list[Question]):
        return retrieve_all(questions, make_index(split_docs(docs), llm), llm)

    def answer_changed(state: FixState) -> dict[str, str]:
        """Answer again every question whose context differs from the original documents."""
        questions = load(state)
        old, new = contexts(state["old_docs"], questions), contexts(fixed_docs(state), questions)
        todo = [q for q in questions if old[q.id] != new[q.id]]
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda q: answer(q.question, new[q.id], llm), todo))
        return {q.id: r for q, r in zip(todo, replies, strict=True)}

    def detect(state: FixState) -> FixState:
        found = analyse(split_docs(state["old_docs"]), split_docs(state["new_docs"]), load(state), llm)
        return {
            "affected": {r["id"]: r["status"] for r in found["results"] if r["status"] != "OK"},
            "outdated": found["outdated"],
            "doc_fixes": {},
            "test_updates": {},
            "problems": {},
            "rounds": 0,
        }

    def propose_doc_fixes(state: FixState) -> FixState:
        diff = diff_chunks(split_docs(state["old_docs"]), split_docs(state["new_docs"]))
        chunks = {c.id: c for c in split_docs(state["new_docs"])}
        fixes = dict(state["doc_fixes"])
        for chunk_id in dict.fromkeys(o["chunk_id"] for o in state["outdated"]):
            if chunk_id in fixes and chunk_id not in state["problems"]:
                continue
            chunk = chunks[chunk_id]
            reasons = " ".join(dict.fromkeys(o["reason"] for o in state["outdated"] if o["chunk_id"] == chunk_id))
            prompt = DOC_FIX_PROMPT.format(
                change=describe(diff), title=chunk.title, text=chunk.text, reasons=reasons,
                feedback=feedback(state, chunk_id),
            )
            body = llm.structured(prompt, SectionRewrite).body.strip()
            body = re.sub(r"\A#+ .*\n+", "", body)  # the model sometimes repeats the heading
            fixes[chunk_id] = {"before": chunk.text, "after": body, "reason": reasons}
        return {"doc_fixes": fixes}

    def propose_test_updates(state: FixState) -> FixState:
        diff = diff_chunks(split_docs(state["old_docs"]), split_docs(fixed_docs(state)))
        answers = answer_changed(state)
        updates = dict(state["test_updates"])
        for q in load(state):
            failing = q.id in answers and not q.passes(answers[q.id])
            if not failing or state["affected"].get(q.id) == "ALREADY FAILING":
                updates.pop(q.id, None)
                continue
            prompt = TEST_UPDATE_PROMPT.format(change=describe(diff), question=q.question, expected=list(q.expected))
            new = llm.structured(prompt, NewExpectation)
            updates.pop(q.id, None)
            if new.expectation_changed and valid(new.expected):
                updates[q.id] = {
                    "question": q.question, "before": list(q.expected), "after": new.expected, "reason": new.reason,
                }
        return {"test_updates": updates, "answers": answers}

    def verify(state: FixState) -> FixState:
        problems = {}
        for q in updated_questions(state):
            reply = state["answers"].get(q.id)
            if reply is None or q.passes(reply) or state["affected"].get(q.id) == "ALREADY FAILING":
                continue
            if q.id in state["test_updates"]:
                problems[q.id] = f"the chatbot's new answer does not match {list(q.expected)}"
            else:
                problems[q.id] = "the answer fails its test and the documentation does not explain why"
        # Has anything been left outdated? Compare the original change with the fixed documents.
        docs = fixed_docs(state)
        diff = diff_chunks(split_docs(state["old_docs"]), split_docs(state["new_docs"]))
        outdated = find_outdated(diff, split_docs(docs), llm)
        for o in outdated:
            problems[o["chunk_id"]] = f"it still says \"{o['quote']}\": {o['reason']}"
        known = {o["chunk_id"] for o in state["outdated"]}
        return {
            "problems": problems,
            "outdated": state["outdated"] + [o for o in outdated if o["chunk_id"] not in known],
            "rounds": state["rounds"] + 1,
        }

    def next_step(state: FixState) -> Literal["propose_doc_fixes", "approve"]:
        # Only documents are retried. Retrying an expected answer because the chatbot fails it would
        # push the test towards whatever the chatbot says, so those problems go to the person.
        documents = any("#" in key for key in state["problems"])
        return "propose_doc_fixes" if documents and state["rounds"] < MAX_ROUNDS else "approve"

    def approve(state: FixState) -> Command[Literal["publish", "__end__"]]:
        # interrupt() saves the state and stops the run. When someone resumes it, this node starts
        # again from the top and interrupt() returns their decision.
        decision = interrupt({
            "summary": summary(state),
            "options": {"all": "documents and expected answers", "docs": "documents only", "reject": "nothing"},
        })
        if decision not in ("all", "docs"):
            return Command(update={"decision": "reject"}, goto=END)
        return Command(update={"decision": decision}, goto="publish")

    def publish(state: FixState) -> FixState:
        with_tests = state["decision"] == "all"
        docs = fixed_docs(state)
        files = {f"docs/{n}": t for n, t in docs.items() if t != state["old_docs"].get(n)}
        questions = updated_questions(state) if with_tests else load(state)
        if with_tests and state["test_updates"]:
            files["questions.json"] = dump_questions(questions)
        originals = {f"docs/{n}": t for n, t in state["old_docs"].items()}
        originals["questions.json"] = dump_questions(load(state))
        red = [q.id for q in questions if q.id in state["answers"] and not q.passes(state["answers"][q.id])]
        return {
            "published": publisher.publish(state["change"], files, originals, summary(state, with_tests)),
            "still_red": red,
        }

    graph = StateGraph(FixState)
    for node in (detect, propose_doc_fixes, propose_test_updates, verify, approve, publish):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "detect")
    graph.add_edge("detect", "propose_doc_fixes")
    graph.add_edge("propose_doc_fixes", "propose_test_updates")
    graph.add_edge("propose_test_updates", "verify")
    graph.add_conditional_edges("verify", next_step)
    graph.add_edge("publish", END)
    return graph.compile(checkpointer=checkpointer)


def resume(graph, thread: str, decision: str) -> dict:
    """Deliver a decision. If publishing failed after an approval, the same decision tries again."""
    config = {"configurable": {"thread_id": thread}}
    snapshot = graph.get_state(config)
    if snapshot.next == ("approve",):
        return graph.invoke(Command(resume=decision), config)
    if snapshot.next == ("publish",) and snapshot.values["decision"] == decision:
        return graph.invoke(None, config)
    raise LookupError(f"Review {thread!r} is not waiting for this decision")


def start_state(change: str, old_docs: dict[str, str], new_docs: dict[str, str], questions: list[Question]) -> FixState:
    rows = [{"id": q.id, "question": q.question, "expected": list(q.expected)} for q in questions]
    return {"change": change, "old_docs": old_docs, "new_docs": new_docs, "questions": rows}
