"""The chatbot under test: retrieve the closest chunks, then answer from them."""

import os
from typing import Protocol

import numpy as np

from .data import Chunk, Question
from .llm import LLM

TOP_K = 3

ANSWER_PROMPT = """You are the customer service assistant of Copperleaf Home, an online furniture shop.
Answer the question using only the information below, in one or two short sentences.
If it is a yes/no question, start with "Yes" or "No".
If the information does not answer the question, say "I don't know".

Information:
{context}

Question: {question}"""


class VectorIndex(Protocol):
    """What the rest of the code needs from a vector store."""

    def search(self, vector: np.ndarray, k: int) -> list[Chunk]: ...


class NumpyIndex:
    def __init__(self, chunks: list[Chunk], llm: LLM):
        self._chunks = chunks
        self._matrix = np.stack(llm.embed_many([chunk_text(c) for c in chunks]))

    def search(self, vector, k):
        # Vectors have length 1, so the dot product is the cosine similarity.
        order = np.argsort(-(self._matrix @ vector), kind="stable")[:k]
        return [self._chunks[i] for i in order]


def make_index(chunks: list[Chunk], llm: LLM) -> VectorIndex:
    """Numpy by default; Postgres with pgvector when DOC_IMPACT_DATABASE_URL is set."""
    url = os.environ.get("DOC_IMPACT_DATABASE_URL")
    if not url:
        return NumpyIndex(chunks, llm)
    from .pgvector import PgVectorIndex

    return PgVectorIndex(chunks, llm, url)


def chunk_text(chunk: Chunk) -> str:
    return f"title: {chunk.title} | text: {chunk.text}"


def embed_chunk(chunk: Chunk, llm: LLM) -> np.ndarray:
    return llm.embed(chunk_text(chunk))


def retrieve_all(questions: list[Question], index: VectorIndex, llm: LLM) -> dict[str, list[Chunk]]:
    """The context each question would get, by question id."""
    vectors = llm.embed_many([f"task: question answering | query: {q.question}" for q in questions])
    return {q.id: index.search(v, TOP_K) for q, v in zip(questions, vectors, strict=True)}


def answer(question: str, context: list[Chunk], llm: LLM) -> str:
    text = "\n\n".join(f"[{c.title}]\n{c.text}" for c in context)
    return llm.text(ANSWER_PROMPT.format(context=text, question=question))
