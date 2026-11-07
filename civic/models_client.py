"""Clients for the three ARGUS model services. Failure is a state (breaker), never an exception storm."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from . import config

log = logging.getLogger("civic.models")


class Breaker:
    def __init__(self, name: str, failures: int = 3, cooldown: float = 60.0):
        self.name, self.max_failures, self.cooldown = name, failures, cooldown
        self.failures, self.open_until = 0, 0.0

    @property
    def open(self) -> bool:
        return time.monotonic() < self.open_until

    def ok(self) -> None:
        self.failures = 0

    def fail(self, why: str) -> None:
        self.failures += 1
        if self.failures >= self.max_failures:
            self.open_until = time.monotonic() + self.cooldown
            log.warning("%s breaker open for %.0fs (%s)", self.name, self.cooldown, why)


class Unavailable(RuntimeError): ...


class Decider:
    """pplx-decider behind the ARGUS model host (C1 contract): typed questions -> calibrated probabilities."""

    def __init__(self, base: str = config.DECIDER_URL):
        self.base = base.rstrip("/")
        self.breaker = Breaker("decider")
        self.model = "pplx-decider"
        self.sem = asyncio.Semaphore(config.ANALYZE_CONCURRENCY)
        self._c: httpx.AsyncClient | None = None
        self.health_doc: dict = {}

    def http(self) -> httpx.AsyncClient:
        if self._c is None:
            self._c = httpx.AsyncClient(timeout=120)
        return self._c

    async def health(self) -> dict:
        try:
            r = await self.http().get(f"{self.base}/decider/health", timeout=5)
            r.raise_for_status()
            d = r.json()
            self.health_doc = d
            self.model = str(d.get("model") or self.model)
            return {"ready": bool(d.get("loaded")) and not d.get("load_error"), "model": self.model, "tiers": {k: (v or {}).get("state") for k, v in (d.get("tiers") or {}).items()}}
        except Exception as e:  # noqa: BLE001
            return {"ready": False, "error": str(e)[:120], "model": self.model}

    async def decide(self, state: str, questions: dict[str, dict], *, tier: str | None = None, priority: str = "bulk", caller: str = "civic-sentinel") -> dict[str, dict]:
        if self.breaker.open:
            raise Unavailable("decider breaker open")
        payload: dict[str, Any] = {"state": state, "questions": questions}
        if tier:
            payload["tier"] = tier
        hdr = {"X-ARGUS-Caller": caller, "X-Decider-Priority": priority, "X-Decider-Deadline-Ms": "110000"}
        async with self.sem:
            for attempt in range(3):
                try:
                    r = await self.http().post(f"{self.base}/decide", json=payload, headers=hdr)
                    if r.status_code in (429, 503):
                        await asyncio.sleep(2 + attempt * 3)
                        continue
                    r.raise_for_status()
                    d = r.json()
                    self.breaker.ok()
                    ans = d.get("answers") or d
                    ans = dict(ans)
                    ans["_tier"] = d.get("tier")
                    return ans
                except (httpx.HTTPError, ValueError) as e:
                    self.breaker.fail(str(e)[:80])
                    if attempt == 2:
                        raise Unavailable(str(e)[:160]) from e
                    await asyncio.sleep(1 + attempt)
        raise Unavailable("decider: retries exhausted")


class Generator:
    """Gemma 4 12B on SGLang (OpenAI-compatible, xgrammar JSON schema)."""

    def __init__(self, base: str = config.GENERATOR_URL, model: str = config.GENERATOR_MODEL):
        self.base = base.rstrip("/")
        self.model = model
        self.breaker = Breaker("generator")
        self.sem = asyncio.Semaphore(max(2, config.ANALYZE_CONCURRENCY))
        self._c: httpx.AsyncClient | None = None

    def http(self) -> httpx.AsyncClient:
        if self._c is None:
            self._c = httpx.AsyncClient(timeout=240)
        return self._c

    async def health(self) -> dict:
        try:
            r = await self.http().get(f"{self.base}/v1/models", timeout=5)
            r.raise_for_status()
            ids = [m.get("id") for m in r.json().get("data", [])]
            return {"ready": True, "model": ids[0] if ids else self.model}
        except Exception as e:  # noqa: BLE001
            return {"ready": False, "error": str(e)[:120], "model": self.model}

    async def json(self, system: str, user: str, schema: dict, *, name: str = "answer", max_tokens: int = 700, temperature: float = 0.1) -> dict:
        if self.breaker.open:
            raise Unavailable("generator breaker open")
        body = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
            "chat_template_kwargs": {"enable_thinking": False},
        }
        async with self.sem:
            for attempt in range(2):
                try:
                    r = await self.http().post(f"{self.base}/v1/chat/completions", json=body)
                    r.raise_for_status()
                    txt = r.json()["choices"][0]["message"]["content"] or "{}"
                    self.breaker.ok()
                    return json.loads(txt)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    self.breaker.fail(str(e)[:80])
                    if attempt == 1:
                        raise Unavailable(str(e)[:160]) from e
                    await asyncio.sleep(2)
        raise Unavailable("generator: retries exhausted")

    async def text(self, system: str, user: str, *, max_tokens: int = 900, temperature: float = 0.2) -> str:
        if self.breaker.open:
            raise Unavailable("generator breaker open")
        body = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "chat_template_kwargs": {"enable_thinking": False},
        }
        async with self.sem:
            try:
                r = await self.http().post(f"{self.base}/v1/chat/completions", json=body)
                r.raise_for_status()
                self.breaker.ok()
                return r.json()["choices"][0]["message"]["content"] or ""
            except (httpx.HTTPError, ValueError, KeyError) as e:
                self.breaker.fail(str(e)[:80])
                raise Unavailable(str(e)[:160]) from e


class Embedder:
    def __init__(self, base: str = config.EMBED_URL):
        self.base = base.rstrip("/")
        self.breaker = Breaker("embed")
        self._c: httpx.AsyncClient | None = None
        self.model = "pplx-embed-v1-0.6b"

    def http(self) -> httpx.AsyncClient:
        if self._c is None:
            self._c = httpx.AsyncClient(timeout=60)
        return self._c

    async def health(self) -> dict:
        try:
            r = await self.http().post(f"{self.base}/v1/embeddings", json={"input": "ok"}, headers={"X-Decider-Priority": "interactive"}, timeout=10)
            r.raise_for_status()
            return {"ready": True, "model": self.model, "dim": len(r.json()["data"][0]["embedding"])}
        except Exception as e:  # noqa: BLE001
            return {"ready": False, "error": str(e)[:120]}

    async def embed(self, texts: list[str], *, priority: str = "bulk") -> list[list[float]] | None:
        if self.breaker.open or not texts:
            return None
        try:
            r = await self.http().post(f"{self.base}/v1/embeddings", json={"input": [t[:4000] for t in texts]}, headers={"X-Decider-Priority": priority})
            r.raise_for_status()
            data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
            self.breaker.ok()
            return [d["embedding"] for d in data]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            self.breaker.fail(str(e)[:80])
            return None


decider = Decider()
generator = Generator()
embedder = Embedder()


async def versions() -> dict:
    d, g, e = await asyncio.gather(decider.health(), generator.health(), embedder.health())
    return {"decider": d.get("model"), "generator": g.get("model"), "embed": e.get("model", "pplx-embed-v1-0.6b")}
