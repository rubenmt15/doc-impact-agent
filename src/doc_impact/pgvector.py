"""Vector search in Postgres with the pgvector extension."""

import hashlib

import numpy as np
import psycopg

from .data import Chunk
from .llm import DIMENSIONS, EMBEDDING_MODEL, LLM
from .rag import chunk_text


def to_sql(vector: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.8g}" for x in vector) + "]"


class PgVectorIndex:
    """Rows are keyed by content, so two versions of a document share every section that did not change."""

    def __init__(self, chunks: list[Chunk], llm: LLM, url: str):
        self._url = url
        self._chunks = {self._key(c): c for c in chunks}
        with psycopg.connect(url) as db:
            db.execute("SELECT pg_advisory_xact_lock(740215)")  # parallel nodes may create the table at once
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
            db.execute(
                "CREATE TABLE IF NOT EXISTS chunk_embeddings "
                f"(key text PRIMARY KEY, embedding vector({DIMENSIONS}) NOT NULL)"
            )
            rows = db.execute("SELECT key FROM chunk_embeddings WHERE key = ANY(%s)", (list(self._chunks),))
            missing = sorted(self._chunks.keys() - {r[0] for r in rows})
            vectors = llm.embed_many([chunk_text(self._chunks[k]) for k in missing])
            for key, vector in zip(missing, vectors, strict=True):
                db.execute(
                    "INSERT INTO chunk_embeddings VALUES (%s, %s::vector) ON CONFLICT (key) DO NOTHING",
                    (key, to_sql(vector)),
                )

    @staticmethod
    def _key(chunk: Chunk) -> str:
        return hashlib.sha256(f"{EMBEDDING_MODEL}|{chunk.id}|{chunk_text(chunk)}".encode()).hexdigest()

    def search(self, vector: np.ndarray, k: int) -> list[Chunk]:
        with psycopg.connect(self._url) as db:
            rows = db.execute(
                "SELECT key FROM chunk_embeddings WHERE key = ANY(%s) ORDER BY embedding <=> %s::vector LIMIT %s",
                (list(self._chunks), to_sql(vector), k),
            ).fetchall()
        return [self._chunks[r[0]] for r in rows]
