"""Compare the tool with rerunning every test, using the hand-written labels."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .data import load_chunks, load_labels, load_questions
from .graph import analyse
from .llm import LLM
from .rag import NumpyIndex, answer, retrieve_all


def rerun_all(chunks, questions, llm) -> set[str]:
    """The baseline: answer every question and return the ids that fail."""
    contexts = retrieve_all(questions, NumpyIndex(chunks, llm), llm)
    with ThreadPoolExecutor(4) as pool:
        replies = pool.map(lambda q: answer(q.question, contexts[q.id], llm), questions)
        return {q.id for q, reply in zip(questions, replies, strict=True) if not q.passes(reply)}


def evaluate_change(data: Path, change: Path, llm: LLM, failing_before: set[str]) -> dict:
    questions = load_questions(data / "questions.json")
    old, new = load_chunks(data / "docs"), load_chunks(data / "docs", change)
    state = analyse(old, new, questions, llm)
    labels = load_labels(change)
    found = {r["id"]: r["status"] for r in state["results"] if r["status"] in ("BROKEN", "STALE")}
    return {
        "change": change.name,
        "split": labels["split"],  # prompts were tuned on "development" changes only
        "trial": llm.trial,
        "expected": labels["affected"],
        "tool": found,
        "tool_calls": state["llm_calls"],
        "tool_docs": sorted({o["chunk_id"].split("#")[0] for o in state["outdated"]}),
        "expected_docs": sorted(labels["outdated_docs"]),
        "baseline": sorted(rerun_all(new, questions, llm) - failing_before),
        "baseline_calls": len(questions),
        "questions": len(questions),
    }


def score(rows: list[dict], key: str) -> dict:
    tp = sum(len(set(r[key]) & set(r["expected"])) for r in rows)
    flagged = sum(len(r[key]) for r in rows)
    expected = sum(len(r["expected"]) for r in rows)
    return {
        "found": tp,
        "expected": expected,
        "false_alarms": flagged - tp,
        "precision": tp / flagged if flagged else None,
        "recall": tp / expected if expected else None,
        "calls_per_change": sum(r[f"{key}_calls"] for r in rows) / len(rows),
    }


def markdown_table(rows: list[dict]) -> str:
    def pct(value):
        return "n/a" if value is None else f"{value:.0%}"

    lines = [
        "| Method | Affected answers found | Precision | False alarms | Model calls per change |",
        "|---|---|---|---|---|",
    ]
    for name, key in (("doc-impact", "tool"), ("Rerun every test", "baseline")):
        s = score(rows, key)
        lines.append(
            f"| {name} | {s['found']}/{s['expected']} ({pct(s['recall'])}) | {pct(s['precision'])} "
            f"| {s['false_alarms']} | {s['calls_per_change']:.1f} |"
        )
    return "\n".join(lines)
