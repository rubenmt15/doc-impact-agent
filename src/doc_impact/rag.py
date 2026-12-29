"""The chatbot under test: retrieve the closest chunks, then answer from them."""

from typing import Protocol

import numpy as np

from .data import Chunk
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
    """What the rest of the code needs from a vector store (pgvector will implement it in phase 3)."""

    def search(self, vector: np.ndarray, k: int) -> list[Chunk]: ...


class NumpyIndex:
    def __init__(self, chunks: list[Chunk], llm: LLM):
        self._chunks = chunks
        self._matrix = np.stack([embed_chunk(c, llm) for c in chunks])

    def search(self, vector, k):
        # Vectors have length 1, so the dot product is the cosine similarity.
        order = np.argsort(-(self._matrix @ vector), kind="stable")[:k]
        return [self._chunks[i] for i in order]


def embed_chunk(chunk: Chunk, llm: LLM) -> np.ndarray:
    return llm.embed(f"title: {chunk.title} | text: {chunk.text}")


def retrieve(question: str, index: VectorIndex, llm: LLM) -> list[Chunk]:
    return index.search(llm.embed(f"task: question answering | query: {question}"), TOP_K)


def answer(question: str, context: list[Chunk], llm: LLM) -> str:
    text = "\n\n".join(f"[{c.title}]\n{c.text}" for c in context)
    return llm.text(ANSWER_PROMPT.format(context=text, question=question))
