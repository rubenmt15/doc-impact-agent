"""HTTP API: start a review, read it, decide.

There is no authentication: run it on localhost or behind something that adds it.
"""

import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, Field

from .data import load_docs, load_questions, split_docs
from .fix import FolderPublisher, Publisher, build_fix_graph, resume, start_state
from .llm import LLM, Gemini


class NewReview(BaseModel):
    change: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,60}$", description="Short name of the change")
    docs: dict[str, str] = Field(min_length=1, description="New text of each changed document, by file name")


class Decision(BaseModel):
    decision: Literal["all", "docs", "reject"]


def create_app(data: Path, llm: LLM, publisher: Publisher, database: Path) -> FastAPI:
    database.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database, check_same_thread=False)
    graph = build_fix_graph(llm, publisher, SqliteSaver(db))
    app = FastAPI(title="doc-impact-agent")

    def config(review: str) -> dict:
        return {"configurable": {"thread_id": review}}

    def view(review: str) -> dict:
        snapshot = graph.get_state(config(review))
        if not snapshot.values:
            raise HTTPException(404, "Unknown review")
        state = snapshot.values
        steps = {("approve",): "waiting for approval", ("publish",): "publishing failed"}
        keys = ("change", "affected", "doc_fixes", "test_updates", "problems", "published", "still_red")
        status = steps.get(snapshot.next) or state.get("decision", "unfinished")
        return {"id": review, "status": status} | {k: state[k] for k in keys if k in state}

    # Plain `def` endpoints: FastAPI runs them in a thread, so a slow model does not block the server.
    @app.post("/reviews", status_code=201)
    def create(body: NewReview) -> dict:
        old = load_docs(data / "docs")
        if bad := [n for n in body.docs if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", n)]:
            raise HTTPException(422, f"Invalid document names: {bad}")
        if all(old.get(n) == t for n, t in body.docs.items()):
            raise HTTPException(422, "These documents are identical to the current ones")
        try:
            split_docs(body.docs)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        review = uuid.uuid4().hex
        state = start_state(body.change, old, old | body.docs, load_questions(data / "questions.json"))
        graph.invoke(state, config(review))
        return view(review)

    @app.get("/reviews/{review}")
    def read(review: str) -> dict:
        return view(review)

    @app.post("/reviews/{review}/decision")
    def decide(review: str, body: Decision) -> dict:
        view(review)  # 404 if it does not exist
        try:
            resume(graph, review, body.decision)
        except LookupError as error:
            raise HTTPException(409, str(error)) from None
        except (httpx.HTTPError, RuntimeError, OSError):
            raise HTTPException(502, "Approved, but publishing failed. Send the same decision to retry.") from None
        return view(review)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


def from_environment() -> FastAPI:
    """Entry point: uvicorn --factory doc_impact.api:from_environment"""
    offline = os.environ.get("DOC_IMPACT_OFFLINE") == "1"
    llm = LLM(Path("recordings/gemini.json"), None if offline else lambda: Gemini(Path(".env")))
    return create_app(Path("data"), llm, FolderPublisher(Path("out")), Path(".doc-impact/api.sqlite"))
