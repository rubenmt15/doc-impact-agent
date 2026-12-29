"""API, GitHub publisher, trace and pgvector. GitHub and Gemini are fakes."""

import base64
import json
import os
from pathlib import Path

import httpx
import pytest
from fakes import GIFTS, QUESTIONS, RETURNS, FakeGemini
from fastapi.testclient import TestClient
from test_fix import FakeFixer

from doc_impact.api import create_app
from doc_impact.data import dump_questions, split_document
from doc_impact.fix import FolderPublisher
from doc_impact.github import GitHubPublisher
from doc_impact.graph import analyse
from doc_impact.llm import LLM
from doc_impact.trace import Trace


class FakeGitHub:
    """Just enough of the REST API to follow a pull request from branch to body."""

    def __init__(self):
        self.refs, self.files, self.pulls, self.writes = {"heads/main": "abc"}, {}, [], []
        self.main, self.down = {}, False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/repos/me/repo")
        body = json.loads(request.content) if request.content else {}
        if self.down:
            return httpx.Response(500)
        if request.method != "GET":
            self.writes.append((request.method, path))
        if path.startswith("/git/ref/"):
            sha = self.refs.get(path.removeprefix("/git/ref/"))
            return httpx.Response(200, json={"object": {"sha": sha}}) if sha else httpx.Response(404)
        if path == "/git/refs":
            self.refs[body["ref"].removeprefix("refs/")] = body["sha"]
            return httpx.Response(201, json={})
        if path.startswith("/contents/"):
            if request.url.params.get("ref") == "abc":
                text = self.main.get(path.removeprefix("/contents/data/"))
                content = base64.b64encode((text or "").encode()).decode()
                return httpx.Response(200, json={"content": content}) if text else httpx.Response(404)
            if request.method == "GET":
                return httpx.Response(200, json={"sha": "old"}) if path in self.files else httpx.Response(404)
            assert body["branch"] != "main"
            assert ("sha" in body) == (path in self.files)
            self.files[path] = base64.b64decode(body["content"]).decode()
            return httpx.Response(200, json={})
        if path == "/pulls" and request.method == "GET":
            return httpx.Response(200, json=self.pulls)
        if path == "/pulls":
            self.pulls.append({"number": 1, "html_url": "https://github.com/me/repo/pull/1"} | body)
            return httpx.Response(201, json=self.pulls[0])
        self.pulls[0] |= body
        return httpx.Response(200, json=self.pulls[0])


def make_client(tmp_path, publisher):
    data = tmp_path / "data"
    (data / "docs").mkdir(parents=True, exist_ok=True)
    (data / "docs/returns.md").write_text(RETURNS.format(30), "utf-8")
    (data / "docs/gifts.md").write_text(GIFTS, "utf-8")
    (data / "questions.json").write_text(dump_questions(QUESTIONS), "utf-8")
    fake = FakeFixer()
    return TestClient(create_app(data, LLM(tmp_path / "rec.json", lambda: fake), publisher, tmp_path / "db.sqlite"))


CHANGE = {"change": "returns-14", "docs": {"returns.md": RETURNS.format(14)}}


def test_api_opens_a_pull_request_only_after_approval(tmp_path):
    github = FakeGitHub()
    publisher = GitHubPublisher("me/repo", "fake-token", transport=httpx.MockTransport(github))
    client = make_client(tmp_path, publisher)
    github.main = {
        "docs/returns.md": RETURNS.format(30), "docs/gifts.md": GIFTS, "questions.json": dump_questions(QUESTIONS),
    }
    review = client.post("/reviews", json=CHANGE).json()
    assert review["status"] == "waiting for approval" and review["affected"] == {"q1": "BROKEN", "q2": "STALE"}
    assert github.writes == []
    # A new server process finds the same review in the checkpoint database.
    client = make_client(tmp_path, publisher)
    github.down = True
    assert client.post(f"/reviews/{review['id']}/decision", json={"decision": "all"}).status_code == 502
    assert client.get(f"/reviews/{review['id']}").json()["status"] == "publishing failed"
    github.down = False
    done = client.post(f"/reviews/{review['id']}/decision", json={"decision": "all"}).json()
    assert done["published"] == "https://github.com/me/repo/pull/1" and done["still_red"] == []
    assert sorted(github.files) == [
        "/contents/data/docs/gifts.md", "/contents/data/docs/returns.md", "/contents/data/questions.json",
    ]
    assert "14 days" in github.files["/contents/data/docs/gifts.md"]
    assert client.post(f"/reviews/{review['id']}/decision", json={"decision": "all"}).status_code == 409


def test_publishing_twice_keeps_one_pull_request():
    github = FakeGitHub()
    publisher = GitHubPublisher("me/repo", "fake-token", transport=httpx.MockTransport(github))
    for summary in ("one", "two"):
        publisher.publish("c", {"docs/a.md": "new"}, {}, summary)
    assert len(github.pulls) == 1 and github.pulls[0]["body"] == "two"


def test_does_not_overwrite_an_edit_merged_after_the_analysis():
    github = FakeGitHub()
    github.main = {"docs/a.md": "edited by someone else"}
    publisher = GitHubPublisher("me/repo", "fake-token", transport=httpx.MockTransport(github))
    with pytest.raises(RuntimeError, match="has changed"):
        publisher.publish("c", {"docs/a.md": "new"}, {"docs/a.md": "old"}, "")
    assert github.writes == []


def test_api_rejects_bad_input(tmp_path):
    client = make_client(tmp_path, FolderPublisher(tmp_path / "out"))
    assert client.get("/reviews/nope").status_code == 404
    for body in (
        CHANGE | {"change": "../evil"},
        CHANGE | {"docs": {"../evil.md": "x"}},
        CHANGE | {"docs": {"returns.md": RETURNS.format(30)}},
        CHANGE | {"docs": {"returns.md": "no sections"}},
    ):
        assert client.post("/reviews", json=body).status_code == 422
    assert not (tmp_path / "out").exists()


def test_trace_records_nodes_and_model_calls(tmp_path):
    fake, trace = FakeGemini(), Trace()
    llm = LLM(tmp_path / "rec.json", lambda: fake)
    llm.on_call = trace.model_call
    old = split_document("returns.md", RETURNS.format(30)) + split_document("gifts.md", GIFTS)
    new = split_document("returns.md", RETURNS.format(14)) + split_document("gifts.md", GIFTS)
    analyse(old, new, QUESTIONS, llm, [trace])
    nodes = [e["node"] for e in trace.events if e["type"] == "node"]
    assert nodes.count("check_question") == 2 and "find_contradictions" in nodes
    trace.save(tmp_path / "t.jsonl")
    assert len((tmp_path / "t.jsonl").read_text("utf-8").splitlines()) == len(trace.events)


@pytest.mark.skipif("TEST_DATABASE_URL" not in os.environ, reason="needs Postgres with pgvector")
def test_pgvector_returns_the_same_chunks_as_numpy(tmp_path):
    from doc_impact.data import load_chunks
    from doc_impact.pgvector import PgVectorIndex
    from doc_impact.rag import NumpyIndex

    llm = LLM(tmp_path / "rec.json", FakeGemini)
    chunks = load_chunks(Path(__file__).parent.parent / "data/docs")
    postgres, numpy_index = PgVectorIndex(chunks, llm, os.environ["TEST_DATABASE_URL"]), NumpyIndex(chunks, llm)
    for text in ("how long is the furniture warranty", "free fabric samples", "gold members"):
        vector = llm.embed(text)
        assert postgres.search(vector, 1) == numpy_index.search(vector, 1)
