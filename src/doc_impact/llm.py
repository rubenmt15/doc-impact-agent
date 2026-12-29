"""Gemini calls, with every response recorded so runs can be replayed without a key."""

import base64
import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

import numpy as np
from dotenv import dotenv_values
from pydantic import BaseModel

CHAT_MODEL = "gemini-3.5-flash-lite"
EMBEDDING_MODEL = "gemini-embedding-2"
DIMENSIONS = 768


class Backend(Protocol):
    def generate(self, prompt: str, schema: type[BaseModel] | None) -> str: ...
    def embed(self, text: str) -> list[float]: ...


class DailyQuotaExhausted(RuntimeError):
    pass


def wait_for_quota(call, attempts: int = 6, sleep=time.sleep):
    """Retry when the server is busy or the per-minute quota runs out; stop at once when the daily one does."""
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except Exception as error:
            message = str(error)
            overloaded = "503" in message or "UNAVAILABLE" in message
            if not overloaded and "429" not in message and "RESOURCE_EXHAUSTED" not in message:
                raise
            quota = ", ".join(dict.fromkeys(re.findall(r"'(?:quotaId|quotaValue)': '([^']+)'", message)))
            if "PerDay" in message:
                raise DailyQuotaExhausted(f"Daily Gemini quota exhausted ({quota}). Finished calls are recorded.") from None
            if attempt == attempts:
                raise
            delay = re.search(r"retry in ([\d.]+)s", message)
            seconds = min(float(delay.group(1)) + 1 if delay else 5.0 * attempt, 65.0)
            print(f"[{'server busy' if overloaded else quota or 'quota'}; waiting {seconds:.0f}s]", file=sys.stderr)
            sleep(seconds)


class Gemini:
    """The real API. The key comes only from the project's .env, never from the environment."""

    def __init__(self, env_file: Path, requests_per_minute: float = 14):
        key = dotenv_values(env_file).get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError(f"This call is not recorded and there is no GEMINI_API_KEY in {env_file}")
        from langchain_core.rate_limiters import InMemoryRateLimiter
        from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

        self._limiter = InMemoryRateLimiter(requests_per_second=requests_per_minute / 60, max_bucket_size=1)
        self._chat = ChatGoogleGenerativeAI(model=CHAT_MODEL, api_key=key, rate_limiter=self._limiter, max_retries=1)
        self._embed_limiter = InMemoryRateLimiter(requests_per_second=1.5, max_bucket_size=5)
        self._embeddings = GoogleGenerativeAIEmbeddings(
            model=EMBEDDING_MODEL, api_key=key, output_dimensionality=DIMENSIONS
        )

    def generate(self, prompt, schema):
        if schema is None:
            return wait_for_quota(lambda: self._chat.invoke(prompt).text)
        chat = self._chat.with_structured_output(schema, method="json_schema")
        return wait_for_quota(lambda: chat.invoke(prompt)).model_dump_json()

    def embed(self, text):
        self._embed_limiter.acquire()
        return wait_for_quota(lambda: self._embeddings.embed_query(text))


class LLM:
    """Looks for a recording first and calls the backend only when there is none.

    `trial` separates repeated measurements: trial 1 never reuses the answers of trial 0.
    Embeddings are shared between trials.
    """

    def __init__(self, recordings: Path, backend=None, trial: int = 0):
        self._path = recordings
        self._make_backend = backend  # zero-argument callable, or None for replay only
        self._backend: Backend | None = None
        self._lock = threading.Lock()
        self._data = json.loads(recordings.read_text("utf-8")) if recordings.exists() else {}
        self.trial = trial
        self.api_calls = 0
        self.on_call = lambda **event: None  # set by Trace

    def _recorded(self, key_parts: list, call):
        key = hashlib.sha256(json.dumps(key_parts, ensure_ascii=False).encode()).hexdigest()[:24]
        event = {"model": key_parts[0], "prompt_chars": len(key_parts[2])}
        if key in self._data:
            self.on_call(**event, recorded=True, seconds=0.0)
            return self._data[key]
        with self._lock:
            if self._backend is None:
                if self._make_backend is None:
                    raise RuntimeError("This call is not recorded. Run without --offline to make it.")
                self._backend = self._make_backend()
        start = time.perf_counter()
        value = call(self._backend)
        self.on_call(**event, recorded=False, seconds=round(time.perf_counter() - start, 3))
        with self._lock:
            self.api_calls += 1
            self._data[key] = value
            self._save()
        return value

    def _save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists():  # keep what another process recorded in the meantime
            self._data = json.loads(self._path.read_text("utf-8")) | self._data
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=0, sort_keys=True, ensure_ascii=False), "utf-8")
        for attempt in range(20):
            try:
                return tmp.replace(self._path)
            except PermissionError:  # Windows: another program is reading the file
                if attempt == 19:
                    raise
                time.sleep(0.1)

    def text(self, prompt: str) -> str:
        return self._recorded([CHAT_MODEL, self.trial, prompt], lambda b: b.generate(prompt, None))

    def structured(self, prompt: str, schema: type[BaseModel]) -> BaseModel:
        key = [CHAT_MODEL, self.trial, prompt, schema.model_json_schema()]
        return schema.model_validate_json(self._recorded(key, lambda b: b.generate(prompt, schema)))

    def embed(self, text: str) -> np.ndarray:
        def call(backend):
            return base64.b64encode(np.asarray(backend.embed(text), dtype="<f4").tobytes()).decode()

        vector = np.frombuffer(base64.b64decode(self._recorded([EMBEDDING_MODEL, DIMENSIONS, text], call)), "<f4")
        return vector / np.linalg.norm(vector)

    def embed_many(self, texts: list[str]) -> list[np.ndarray]:
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(self.embed, texts))
