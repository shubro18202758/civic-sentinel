"""Shared fixtures. Integration tests run the real application and SQL against a separate database (civic_test) with model services faked, so
they need no GPU and never touch live data. Point CIVIC_TEST_DSN elsewhere if needed; tests that find no database are skipped."""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TEST_DSN = os.environ.get("CIVIC_TEST_DSN", "postgresql://civic:civic_rmc_2026@127.0.0.1:55433/civic_test")
_tmp = tempfile.mkdtemp(prefix="civic-test-")
os.environ.update(
    CIVIC_DSN=TEST_DSN,
    CIVIC_SCHEDULER="0",
    CIVIC_LOG_FILE=f"{_tmp}/api.log",
    CIVIC_DEMO_USERS="1",
    CIVIC_ENV="pilot",
    CIVIC_BACKUP_DIR=f"{_tmp}/backups",
    CIVIC_JWT_SECRET="test-secret-for-the-test-database-only-000",
    CIVIC_ALLOW_PRIVATE_FEEDS="0",
)

import httpx  # noqa: E402
import pytest  # noqa: E402

from civic import analytics, auth, db, ingest, nlp, taxonomy  # noqa: E402
from civic import models_client as mc  # noqa: E402
from civic.api import app  # noqa: E402

LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


CATEGORY_WORDS = [
    (r"garbage|kachro|કચરો", "waste_management", "garbage_accumulation"),
    (r"water|paani|પાણી", "water_supply", "supply_interruption"),
    (r"drain|gutter|ગટર", "drainage_sewerage", "blocked_drain"),
    (r"traffic|signal", "traffic_parking", "congestion"),
    (r"street light|dark street", "street_lighting", "light_not_working"),
    (r"dengue|mosquito", "public_health_sanitation", "mosquito_breeding"),
    (r"garden|park\b", "parks_public_spaces", "garden_maintenance"),
    (r"property tax|certificate|fire", "other_civic", "taxes_fees"),
    (r"pothole|road|khado", "roads_infrastructure", "pothole"),
]


def _answer(value, p=0.9, options=None):
    return {"value": value, "probability": p, "confidence": p, "distribution": {value: p} | {o: (1 - p) / max(1, len(options) - 1) for o in (options or []) if o != value}}


class FakeDecider:
    """Keyword rules instead of a model: enough to drive the real pipeline, storage and analytics deterministically."""

    calls: list = []
    down = False

    async def decide(self, state, questions, *, tier=None, priority="bulk", caller="t"):
        if self.down:
            raise mc.Unavailable("decider down (test)")
        FakeDecider.calls.append((tier, sorted(questions)))
        if "same" in questions:  # only an explicit marker counts as the same incident, so tests control it
            p = 0.97 if state.count("SAMEINCIDENT") >= 2 else 0.05
            return {"same": {"value": p, "probability": p}, "_tier": tier}
        text = state.split("POST:\n", 1)[-1]
        low = text.lower()
        cat, issue = next(((c, i) for pat, c, i in CATEGORY_WORDS if re.search(pat, low)), ("not_civic", "other"))
        out = {}
        if "relevant" in questions:
            v = 0.9 if cat != "not_civic" else 0.05
            out["relevant"] = {"value": v, "probability": v}
        if "language" in questions:
            out["language"] = _answer("en", 0.9, ["gu", "hi", "en", "mixed", "unknown"])
        if "primary_category" in questions:
            out["primary_category"] = _answer(cat, 0.9)
            second = "drainage_sewerage" if "and drain" in low else "none"
            out["secondary_category"] = _answer(second, 0.8)
            out["intent"] = _answer("complaint" if "please" in low or "fix" in low else "general", 0.85)
            sentiment = "positive" if "thanks" in low or "good" in low else "neutral" if "notice" in low else "negative"
            p = 0.3 if "unsure" in low else 0.8
            out["sentiment"] = _answer(sentiment, p)
            out["sentiment_target"] = _answer("rmc", 0.7)
            out["severity"] = {"value": 2.0, "probability": 0.6}
        if "content_type" in questions:
            out["content_type"] = _answer("first_person_report", 0.8)
        if "issue_type" in questions:
            out["issue_type"] = _answer(issue, 0.7)
        out["_tier"] = tier
        return out

    async def health(self):
        return {"ready": True, "model": "fake-decider", "tiers": {"flash": "loaded", "full": "loaded"}}

    breaker = mc.Breaker("fake")


class FakeGenerator:
    model = "fake-generator"
    breaker = mc.Breaker("fake")
    down = False
    last_user = ""
    exec_text = "In the window, reports were reviewed. Online feedback is not a representative poll; investigate."

    async def json(self, system, user, schema, *, name="answer", max_tokens=700, temperature=0.1):
        if self.down:
            raise mc.Unavailable("generator down (test)")
        FakeGenerator.last_user = user
        if name == "civic_extract":
            return {"summary_en": user[:80], "key_phrases": ["road damage"] if "road" in user.lower() else ["civic issue"], "locations": [], "sarcasm": "sarcastic" in user.lower()}
        if name == "dept_summary":
            ids = [int(x) for x in re.findall(r"\[rec:(\d+)\]", user)]
            return {
                "claims": [{"text": "Residents reported problems", "record_ids": ids[:2]}, {"text": "A claim citing a record outside the evidence", "record_ids": [999999999]}],
                "priorities": [{"title": "Check this", "reason": "Several reports", "evidence_ids": ids[:1]}],
                "conflicts_or_uncertainty": "Thin evidence.",
            }
        return {"title": "Emerging issue", "what_is_new": "Something new."}

    async def text(self, system, user, *, max_tokens=900, temperature=0.2):
        if self.down:
            raise mc.Unavailable("generator down (test)")
        return self.exec_text

    async def health(self):
        return {"ready": True, "model": self.model}


class FakeEmbedder:
    model = "fake-embed"
    breaker = mc.Breaker("fake")

    async def embed(self, texts, *, priority="bulk"):
        out = []
        for t in texts:
            v = [0.0] * 1024
            for tok in re.findall(r"\w+", t.lower()):
                v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 1024] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out

    async def health(self):
        return {"ready": True, "model": self.model, "dim": 1024}


FAKE_DECIDER, FAKE_GENERATOR, FAKE_EMBEDDER = FakeDecider(), FakeGenerator(), FakeEmbedder()


def install_fakes() -> None:
    for module_name in ("civic.nlp", "civic.analytics", "civic.emerging", "civic.reports", "civic.api", "civic.models_client", "civic.metrics"):
        module = sys.modules[module_name]
        for attr, fake in (("decider", FAKE_DECIDER), ("generator", FAKE_GENERATOR), ("embedder", FAKE_EMBEDDER)):
            if hasattr(module, attr):
                setattr(module, attr, fake)

    async def versions():
        return {"decider": "fake-decider", "generator": "fake-generator", "embed": "fake-embed"}

    nlp.versions = versions


TABLES = "gold_labels, annotation_tasks, annotation_sets, deletion_requests, erasure_tombstones, notifications, ward_boundaries, heartbeats, analysis_failures, source_feed_state, reviews, record_review_state, record_locations, analyses, source_runs, records, alerts, emerging_topics, summaries, reports, audit_log, evaluations, settings, users, alert_rules, sources, gazetteer"


async def _reset() -> None:
    await db.init_schema()
    await db.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
    await db.set_setting("migrations", [m[0] for m in db.MIGRATIONS])
    await taxonomy.refresh(force=True)
    await ingest.ensure_sources()
    await analytics.ensure_rules()
    await auth.ensure_demo_users()
    await ingest.load_gazetteer()
    await nlp.gazetteer(force=True)
    auth._ip_failures.clear()


@pytest.fixture(scope="session", autouse=True)
def _database():
    try:
        run(db.fetchval("SELECT 1"))
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"test database unavailable: {e}", allow_module_level=True)
    install_fakes()
    yield
    run(db.close())


@pytest.fixture()
def fresh():
    """A clean database with sources, rules, demo users and the gazetteer."""
    run(_reset())
    FAKE_DECIDER.down = False
    FAKE_GENERATOR.down = False
    FAKE_GENERATOR.exec_text = FakeGenerator.exec_text
    ingest.TRANSPORT = None
    yield


class Api:
    """Synchronous test client over the real ASGI app."""

    def __init__(self, token: str | None = None):
        self.token = token

    def request(self, method: str, path: str, **kw) -> httpx.Response:
        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                headers = kw.pop("headers", {}) | ({"Authorization": f"Bearer {self.token}"} if self.token else {})
                return await c.request(method, path, headers=headers, **kw)

        return run(go())

    def get(self, path: str, **kw) -> httpx.Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw) -> httpx.Response:
        return self.request("POST", path, **kw)

    def put(self, path: str, **kw) -> httpx.Response:
        return self.request("PUT", path, **kw)

    def delete(self, path: str, **kw) -> httpx.Response:
        return self.request("DELETE", path, **kw)


PASSWORDS = {u: p for u, p, _, _ in auth.DEMO_USERS}


def login(username: str) -> Api:
    r = Api().post("/api/auth/login", json={"username": username, "password": PASSWORDS[username]})
    assert r.status_code == 200, r.text
    return Api(r.json()["token"])


@pytest.fixture()
def admin(fresh):
    return login("admin")


def add_records(items: list[dict], source: str = "reddit-public", *, synthetic: bool = False) -> list[int]:
    """Insert records and run the real analysis pipeline on them with the fake models. Returns their ids in order."""
    payload = []
    for i, it in enumerate(items):
        payload.append(
            {
                "source_record_id": it.get("sid") or f"t-{source}-{hashlib.md5(it['text'].encode()).hexdigest()[:10]}-{i}",
                "url": it.get("url", "https://example.org/post"),
                "published_at": it.get("published_at"),
                "text": it["text"],
                "location": it.get("location"),
            }
        )
    run(ingest.insert_items(source, payload, synthetic=synthetic))
    run(nlp.analyze_pending(500))
    return [run(db.fetchval("SELECT id FROM records WHERE source_id=$1 AND source_record_id=$2", source, p["source_record_id"])) for p in payload]
