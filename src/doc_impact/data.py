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
    chunks = []
    for section in sections:
        heading, _, body = section.partition("\n")
        chunks.append(Chunk(f"{name}#{heading.strip()}", f"{title} > {heading.strip()}", body.strip()))
    return chunks


def load_chunks(folder: Path, change: Path | None = None) -> list[Chunk]:
    """Chunks of every document in `folder`; files in `change` replace those with the same name."""
    files = {p.name: p for p in sorted(folder.glob("*.md"))}
    if change:
        files |= {p.name: p for p in sorted(change.glob("*.md"))}
    return [c for name in sorted(files) for c in split_document(name, files[name].read_text("utf-8"))]


def load_questions(path: Path) -> list[Question]:
    return [Question(q["id"], q["question"], tuple(q["expected"])) for q in json.loads(path.read_text("utf-8"))]


def load_labels(change: Path) -> dict:
    return json.loads((change / "labels.json").read_text("utf-8"))
