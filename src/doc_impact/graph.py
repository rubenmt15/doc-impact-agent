"""The LangGraph workflow that finds the answers a document change affects.

read_diff -+- find_changed_contexts -+- select_questions - check_question (x N) - report
           +- find_contradictions ---+
"""

import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field

from .data import Chunk, Question
from .llm import LLM
from .rag import answer, embed_chunk, make_index, retrieve_all

CANDIDATES = 8

CONTRADICTION_PROMPT = """A company changed one section of its documentation.

Section: {title}
Before: {old}
After: {new}

Sections of other documents, which nobody has updated:
{candidates}

Which of these sections are now outdated because they still state a fact that the change replaced?
Include a section only if a specific statement in it contradicts the new version.
Do not include sections that cover a different case with its own rule.
If the change does not alter any fact, return an empty list."""

STALE_PROMPT = """A company changed its documentation:
{change}

This statement in another document was not updated and contains an outdated fact:
"{quote}"
Reason: {reason}
Only the fact replaced by the change is outdated. Anything else in the statement is still true.

A chatbot was asked: {question}
It answered: {answer}

Does the answer itself state the outdated fact, so that it would mislead this customer?"""


class Contradiction(BaseModel):
    section: int = Field(description="Number of the outdated section")
    quote: str = Field(description="The outdated statement, copied word for word")
    reason: str = Field(description="Why it contradicts the change, in one short sentence")


class Contradictions(BaseModel):
    outdated: list[Contradiction]


class StaleVerdict(BaseModel):
    # The model fills the fields in order, so it has to name the fact before judging the answer.
    replaced_fact: str = Field(description="The value that is no longer true, and what it applies to")
    facts_in_answer: list[str] = Field(description="Every value the answer gives, and what each applies to")
    repeats_outdated_information: bool = Field(description="True only if any of those is the replaced value")


class Outdated(TypedDict):
    chunk_id: str
    quote: str
    reason: str


class Result(TypedDict):
    id: str
    question: str
    status: Literal["BROKEN", "STALE", "OK", "ALREADY FAILING"]
    answer: str
    source: str  # the outdated document behind a STALE answer


class State(TypedDict, total=False):
    old_chunks: list[Chunk]
    new_chunks: list[Chunk]
    questions: list[Question]
    diff: list[tuple[Chunk | None, Chunk | None]]
    changed_contexts: list[str]
    outdated: list[Outdated]
    to_check: list[dict]
    # Many check_question runs write these keys at once, so a reducer adds their values together.
    results: Annotated[list[Result], operator.add]
    llm_calls: Annotated[int, operator.add]


def diff_chunks(old_chunks: list[Chunk], new_chunks: list[Chunk]) -> list[tuple[Chunk | None, Chunk | None]]:
    old, new = {c.id: c for c in old_chunks}, {c.id: c for c in new_chunks}
    return [(old.get(i), new.get(i)) for i in sorted(old.keys() | new.keys()) if old.get(i) != new.get(i)]


def describe(diff) -> str:
    return "\n\n".join(
        f"[{(new or old).title}]\nBefore: {old.text if old else '(did not exist)'}\n"
        f"After: {new.text if new else '(deleted)'}"
        for old, new in diff
    )


def read_diff(state: State) -> State:
    return {"diff": diff_chunks(state["old_chunks"], state["new_chunks"])}


def find_outdated(diff, chunks: list[Chunk], llm: LLM) -> list[Outdated]:
    """Sections about the same topic as the change that still say what the old version said."""
    changed_ids = {c.id for pair in diff for c in pair if c}
    index = make_index([c for c in chunks if c.id not in changed_ids], llm)
    outdated: list[Outdated] = []
    for old, new in diff:
        candidates = index.search(embed_chunk(old or new, llm), CANDIDATES)
        prompt = CONTRADICTION_PROMPT.format(
            title=(new or old).title,
            old=old.text if old else "(this section did not exist)",
            new=new.text if new else "(section deleted)",
            candidates="\n\n".join(f"{n}. [{c.title}]\n{c.text}" for n, c in enumerate(candidates, 1)),
        )
        for item in llm.structured(prompt, Contradictions).outdated:
            if 1 <= item.section <= len(candidates):
                chunk_id = candidates[item.section - 1].id
                outdated.append({"chunk_id": chunk_id, "quote": item.quote, "reason": item.reason})
    return outdated


def build_graph(llm: LLM):
    def contexts(state: State, chunks: list[Chunk]) -> dict[str, list[Chunk]]:
        return retrieve_all(state["questions"], make_index(chunks, llm), llm)

    def find_changed_contexts(state: State) -> State:
        """Same context, same prompt: only questions that now retrieve different text can break."""
        old, new = contexts(state, state["old_chunks"]), contexts(state, state["new_chunks"])
        return {"changed_contexts": [i for i in old if old[i] != new[i]]}

    def find_contradictions(state: State) -> State:
        outdated = find_outdated(state["diff"], state["new_chunks"], llm)
        return {"outdated": outdated, "llm_calls": len(state["diff"])}

    def select_questions(state: State) -> State:
        """Keep the questions whose context changed or includes an outdated section."""
        to_check, change = [], describe(state["diff"])
        old, new = contexts(state, state["old_chunks"]), contexts(state, state["new_chunks"])
        for q in state["questions"]:
            context_ids = {c.id for c in new[q.id]}
            outdated = [o for o in state["outdated"] if o["chunk_id"] in context_ids]
            if outdated or q.id in state["changed_contexts"]:
                to_check.append({"question": q, "old": old[q.id], "new": new[q.id], "outdated": outdated, "change": change})
        return {"to_check": to_check}

    def fan_out(state: State):
        """`Send` starts one check_question per item. How many is only known at run time."""
        return [Send("check_question", item) for item in state["to_check"]] or "report"

    def check_question(item: dict) -> State:
        q: Question = item["question"]
        reply, calls = answer(q.question, item["new"], llm), 1
        status, source = "OK", ""
        if not q.passes(reply):
            # Do not blame the change for a test that was already failing.
            calls += 1
            status = "BROKEN" if q.passes(answer(q.question, item["old"], llm)) else "ALREADY FAILING"
        else:
            for o in item["outdated"]:
                calls += 1
                prompt = STALE_PROMPT.format(change=item["change"], quote=o["quote"], reason=o["reason"], question=q.question, answer=reply)
                if llm.structured(prompt, StaleVerdict).repeats_outdated_information:
                    status, source = "STALE", o["chunk_id"].split("#")[0]
                    break
        result: Result = {"id": q.id, "question": q.question, "status": status, "answer": reply, "source": source}
        return {"results": [result], "llm_calls": calls}

    def report(state: State) -> State:
        return {}  # joins the parallel checks; the CLI prints the final state

    graph = StateGraph(State)
    for node in (read_diff, find_changed_contexts, find_contradictions, select_questions, check_question, report):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "read_diff")
    graph.add_edge("read_diff", "find_changed_contexts")
    graph.add_edge("read_diff", "find_contradictions")
    graph.add_edge(["find_changed_contexts", "find_contradictions"], "select_questions")
    graph.add_conditional_edges("select_questions", fan_out, ["check_question", "report"])
    graph.add_edge("check_question", "report")
    graph.add_edge("report", END)
    return graph.compile()


def analyse(old: list[Chunk], new: list[Chunk], questions: list[Question], llm: LLM, callbacks=None) -> State:
    state = {"old_chunks": old, "new_chunks": new, "questions": questions, "results": [], "llm_calls": 0}
    final = build_graph(llm).invoke(state, {"max_concurrency": 4, "callbacks": callbacks})
    final["results"].sort(key=lambda r: r["id"])
    return final
