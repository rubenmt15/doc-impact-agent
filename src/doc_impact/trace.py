"""A local trace: which node ran, for how long, and every model call it needed."""

import json
import threading
import time
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler


class Trace(BaseCallbackHandler):
    """LangGraph reports each node through LangChain callbacks; the LLM class reports its calls."""

    def __init__(self):
        self.events: list[dict] = []
        self._running: dict = {}
        self._start = time.perf_counter()
        self._lock = threading.Lock()

    def _add(self, **event):
        with self._lock:
            self.events.append({"at": round(time.perf_counter() - self._start, 3), **event})

    def model_call(self, **event):
        self._add(type="model", **event)

    def on_chain_start(self, serialized, inputs, *, run_id, metadata=None, name=None, **kwargs):
        node = (metadata or {}).get("langgraph_node")
        if node and name == node:  # skip the graph itself and its internal steps
            self._running[run_id] = (node, time.perf_counter())

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._finish(run_id)

    def on_chain_error(self, error, *, run_id, **kwargs):
        self._finish(run_id, error=type(error).__name__)

    def _finish(self, run_id, **extra):
        if run_id in self._running:
            node, start = self._running.pop(run_id)
            self._add(type="node", node=node, seconds=round(time.perf_counter() - start, 3), **extra)

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in self.events), "utf-8", newline="\n")
