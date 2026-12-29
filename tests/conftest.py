import pytest


@pytest.fixture(autouse=True)
def one_chunk_per_question(monkeypatch):
    monkeypatch.setattr("doc_impact.rag.TOP_K", 1)
