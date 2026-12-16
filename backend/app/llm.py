"""Async Ollama client with serialised access (one generation at a time on CPU).

Every public method either returns a result or raises LLMError, so the agents
can fall back to deterministic behaviour instead of crashing.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncIterator, Optional

import httpx

from .config import settings


class LLMError(Exception):
    pass


class LLM:
    def __init__(self) -> None:
        self._sem: Optional[asyncio.Semaphore] = None
        self._client: Optional[httpx.AsyncClient] = None
        self._status = {"ok": False, "checked": 0.0, "detail": "not checked"}

    # lazily created inside the running loop
    def _lock(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(1)
        return self._sem

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # ----------------------------------------------------------------- health
    async def health(self, max_age: float = 8.0) -> dict:
        if not settings.LLM_ENABLED:
            return {"ok": False, "detail": "disabled (HA_LLM_ENABLED=0)", "model": settings.OLLAMA_MODEL}
        if time.time() - self._status["checked"] < max_age:
            return {**self._status, "model": settings.OLLAMA_MODEL}
        try:
            r = await self.client().get(f"{settings.OLLAMA_URL}/api/tags", timeout=2.5)
            r.raise_for_status()
            names = [m.get("name", "") for m in r.json().get("models", [])]
            want = settings.OLLAMA_MODEL
            ok = any(n == want or n.startswith(want) for n in names)
            self._status = {"ok": ok, "checked": time.time(),
                            "detail": "ready" if ok else f"model '{want}' not found; run: ollama pull {want}"}
        except Exception as e:  # connection refused, timeout ...
            self._status = {"ok": False, "checked": time.time(), "detail": f"Ollama not reachable ({type(e).__name__})"}
        return {**self._status, "model": settings.OLLAMA_MODEL}

    async def available(self) -> bool:
        return bool((await self.health())["ok"])

    # ---------------------------------------------------------------- helpers
    def _payload(self, messages: list[dict], *, stream: bool, num_predict: int,
                 json_mode: bool = False, temperature: float = 0.2) -> dict:
        opts = {"temperature": temperature, "num_ctx": settings.LLM_NUM_CTX, "num_predict": num_predict,
                "top_p": 0.9, "repeat_penalty": 1.1}
        if settings.LLM_THREADS > 0:
            opts["num_thread"] = settings.LLM_THREADS
        p = {"model": settings.OLLAMA_MODEL, "messages": messages, "stream": stream,
             "options": opts, "keep_alive": settings.LLM_KEEP_ALIVE}
        if json_mode:
            p["format"] = "json"
        return p

    # -------------------------------------------------------------- generation
    async def chat_json(self, messages: list[dict], num_predict: int = 160) -> dict:
        """One non-streaming call that must return a JSON object."""
        async with self._lock():
            try:
                r = await self.client().post(
                    f"{settings.OLLAMA_URL}/api/chat",
                    json=self._payload(messages, stream=False, num_predict=num_predict, json_mode=True, temperature=0.0),
                    timeout=settings.LLM_EXTRACT_TIMEOUT)
                r.raise_for_status()
                text = r.json()["message"]["content"]
                return json.loads(text)
            except (httpx.HTTPError, KeyError, json.JSONDecodeError, asyncio.TimeoutError) as e:
                self._status["checked"] = 0.0
                raise LLMError(f"{type(e).__name__}: {e}") from e

    async def stream_chat(self, messages: list[dict], num_predict: int | None = None) -> AsyncIterator[str]:
        """Yield text chunks as they are generated."""
        num_predict = num_predict or settings.LLM_REPORT_TOKENS
        started = time.time()
        async with self._lock():
            try:
                async with self.client().stream(
                        "POST", f"{settings.OLLAMA_URL}/api/chat",
                        json=self._payload(messages, stream=True, num_predict=num_predict),
                        timeout=httpx.Timeout(10.0, read=settings.LLM_FIRST_TOKEN_TIMEOUT)) as r:
                    if r.status_code != 200:
                        raise LLMError(f"HTTP {r.status_code}")
                    lines = r.aiter_lines().__aiter__()
                    first = True
                    while True:
                        if time.time() - started > settings.LLM_REPORT_TIMEOUT:
                            raise LLMError("report timed out")
                        try:
                            line = await asyncio.wait_for(
                                lines.__anext__(), settings.LLM_FIRST_TOKEN_TIMEOUT if first else 60)
                        except StopAsyncIteration:
                            return
                        if not line.strip():
                            continue
                        obj = json.loads(line)
                        chunk = obj.get("message", {}).get("content", "")
                        if chunk:
                            first = False
                            yield chunk
                        if obj.get("done"):
                            return
            except (httpx.HTTPError, json.JSONDecodeError, asyncio.TimeoutError) as e:
                self._status["checked"] = 0.0
                raise LLMError(f"{type(e).__name__}: {e}") from e

    async def warmup(self) -> None:
        """Load the model into RAM so the first real request is not slow."""
        try:
            if await self.available():
                async with self._lock():
                    await self.client().post(
                        f"{settings.OLLAMA_URL}/api/chat",
                        json=self._payload([{"role": "user", "content": "hi"}], stream=False, num_predict=1),
                        timeout=settings.LLM_FIRST_TOKEN_TIMEOUT)
        except Exception:
            pass


llm = LLM()
