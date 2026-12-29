"""Load the documents, the test questions and the labelled changes."""

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Chunk:
    """One `##` section of a document. `id` is stable across versions of the document."""

    id: str  # "returns.md#Return window"
    title: str  # "Returns > Return window"
    text: str


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    expected: tuple[str, ...]  # regular expressions that must all match the answer

    def passes(self, answer: str) -> bool:
        return all(re.search(p, answer.strip(), re.IGNORECASE) for p in self.expected)


def split_document(name: str, text: str) -> list[Chunk]:
    title, *sections = re.split(r"^## ", text, flags=re.MULTILINE)
    title = title.strip().removeprefix("# ")
    headings = [s.partition("\n")[0].strip() for s in sections]
    # Text outside a section, or two sections with one name, could change without being noticed.
    if not sections or "\n" in title or len(set(headings)) != len(headings):
        raise ValueError(f"{name}: a document needs a title and then `##` sections with different names")
    chunks = []
    for section in sections:
        heading, _, body = section.partition("\n")
        chunks.append(Chunk(f"{name}#{heading.strip()}", f"{title} > {heading.strip()}", body.strip()))
    return chunks


def load_docs(folder: Path, change: Path | None = None) -> dict[str, str]:
    """Text of every document by name; files in `change` replace those with the same name."""
    docs = {p.name: p.read_text("utf-8") for p in folder.glob("*.md")}
    if change:
        docs |= {p.name: p.read_text("utf-8") for p in change.glob("*.md")}
    return docs


def split_docs(docs: dict[str, str]) -> list[Chunk]:
    return [c for name in sorted(docs) for c in split_document(name, docs[name])]


def load_chunks(folder: Path, change: Path | None = None) -> list[Chunk]:
    return split_docs(load_docs(folder, change))


def replace_section(text: str, heading: str, body: str) -> str:
    pattern = rf"(^## {re.escape(heading)}[ \t]*\n)(.*?)(?=^## |\Z)"
    new, count = re.subn(pattern, lambda m: f"{m[1]}{body.strip()}\n\n", text, flags=re.MULTILINE | re.DOTALL)
    if count != 1:
        raise ValueError(f"Expected one section called {heading!r}, found {count}")
    return new.rstrip("\n") + "\n"


def load_questions(path: Path) -> list[Question]:
    return [Question(q["id"], q["question"], tuple(q["expected"])) for q in json.loads(path.read_text("utf-8"))]


def dump_questions(questions: list[Question]) -> str:
    rows = [{"id": q.id, "question": q.question, "expected": list(q.expected)} for q in questions]
    return "[\n" + ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n"


def load_labels(change: Path) -> dict:
    return json.loads((change / "labels.json").read_text("utf-8"))
