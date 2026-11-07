"""asyncpg pool, small query helpers, the tamper-evident audit log and data migrations."""

from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import asyncpg

from . import config

_pool: asyncpg.Pool | None = None
_loop: asyncio.AbstractEventLoop | None = None
_lock = asyncio.Lock()


async def _init_conn(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def pool() -> asyncpg.Pool:
    global _pool, _loop, _lock
    loop = asyncio.get_running_loop()
    if _pool is not None and _loop is not loop:  # a new event loop (tests, CLI): the old pool cannot be used from it
        _pool, _lock = None, asyncio.Lock()
    if _pool is None:
        async with _lock:
            if _pool is None:
                # Prepared statements switch to a generic plan after five runs; for these windowed analytics that plan was 15 times slower than a fresh one.
                _pool = await asyncpg.create_pool(config.DSN, min_size=1, max_size=10, init=_init_conn, server_settings={"plan_cache_mode": "force_custom_plan"})
                _loop = loop
    return _pool


async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def init_schema() -> None:
    sql = (Path(__file__).parent / "schema.sql").read_text()
    p = await pool()
    async with p.acquire() as c:
        await c.execute(sql)
    await migrate()


async def fetch(sql: str, *args: Any) -> list[asyncpg.Record]:
    p = await pool()
    async with p.acquire() as c:
        return await c.fetch(sql, *args)


async def fetchrow(sql: str, *args: Any) -> asyncpg.Record | None:
    p = await pool()
    async with p.acquire() as c:
        return await c.fetchrow(sql, *args)


async def fetchval(sql: str, *args: Any) -> Any:
    p = await pool()
    async with p.acquire() as c:
        return await c.fetchval(sql, *args)


async def execute(sql: str, *args: Any) -> str:
    p = await pool()
    async with p.acquire() as c:
        return await c.execute(sql, *args)


@asynccontextmanager
async def transaction():
    """Yields a connection inside a transaction, for writes that must land together."""
    p = await pool()
    async with p.acquire() as c:
        async with c.transaction():
            yield c


# --- audit log ------------------------------------------------------------------------------------------------------
AUDIT_LOCK_KEY = 58158  # advisory lock that serialises the hash chain


def _audit_hash(prev: str | None, ts: str, actor: str | None, action: str, target: str | None, detail: dict) -> str:
    body = json.dumps([prev, ts, actor, action, target, detail], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


async def audit(actor: str | None, action: str, target: str | None = None, detail: dict | None = None) -> None:
    """Append an audit entry. Each entry chains the hash of its predecessor, so an edit or deletion is detectable."""
    detail = detail or {}
    async with transaction() as c:
        await c.execute("SELECT pg_advisory_xact_lock($1)", AUDIT_LOCK_KEY)
        prev = await c.fetchval("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1")
        ts = await c.fetchval("SELECT now()")
        h = _audit_hash(prev, ts.isoformat(), actor, action, target, detail)
        await c.execute(
            "INSERT INTO audit_log(ts, actor, action, target, detail, prev_hash, entry_hash) VALUES ($1,$2,$3,$4,$5,$6,$7)",
            ts,
            actor,
            action,
            target,
            detail,
            prev,
            h,
        )


async def audit_verify(batch: int = 5000) -> dict:
    """Walk the whole chain in batches. Entries written before the chain existed (entry_hash NULL) are counted, not judged."""
    prev = None
    checked = legacy = last_id = 0
    while True:
        rows = await fetch("SELECT id, ts, actor, action, target, detail, prev_hash, entry_hash FROM audit_log WHERE id > $1 ORDER BY id LIMIT $2", last_id, batch)
        if not rows:
            return {"ok": True, "checked": checked, "legacy_unchained": legacy}
        for r in rows:
            last_id = r["id"]
            if r["entry_hash"] is None:
                legacy += 1
                continue
            if r["prev_hash"] != prev:
                return {"ok": False, "broken_at": r["id"], "reason": "previous-hash mismatch (an entry was removed or inserted)", "checked": checked}
            if _audit_hash(r["prev_hash"], r["ts"].isoformat(), r["actor"], r["action"], r["target"], dict(r["detail"] or {})) != r["entry_hash"]:
                return {"ok": False, "broken_at": r["id"], "reason": "content hash mismatch (an entry was edited)", "checked": checked}
            prev = r["entry_hash"]
            checked += 1


async def setting(key: str, default: Any = None) -> Any:
    v = await fetchval("SELECT value FROM settings WHERE key=$1", key)
    return default if v is None else v


async def set_setting(key: str, value: Any) -> None:
    await execute("INSERT INTO settings(key,value) VALUES ($1,$2) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", key, value)


def anon_id(value) -> str:
    """Post ids that embed an account name (Mastodon URLs, Bluesky at:// URIs) are stored hashed: enough to deduplicate, nothing about the person."""
    return "h:" + hashlib.sha256(str(value).encode()).hexdigest()[:24]


def vec(v: list[float] | None) -> str | None:
    return None if v is None else "[" + ",".join(f"{x:.6f}" for x in v) + "]"


# --- data migrations (run once, in order, recorded in settings) -------------------------------------------------------
async def _m_gold_to_table(c: asyncpg.Connection) -> None:
    """Gold labels of the synthetic set moved from records.lang_hint (JSON) to gold_labels."""
    rows = await c.fetch("SELECT id, lang_hint FROM records WHERE source_id='synthetic-demo' AND lang_hint LIKE '{%'")
    for r in rows:
        await c.execute(
            "INSERT INTO gold_labels(record_id,set_name,annotator,labels) VALUES ($1,'synthetic','authored',$2) ON CONFLICT DO NOTHING",
            r["id"],
            json.loads(r["lang_hint"]),
        )
    await c.execute("UPDATE records SET lang_hint=NULL WHERE source_id='synthetic-demo' AND lang_hint LIKE '{%'")


async def _m_close_prev_engine_alerts(c: asyncpg.Connection) -> None:
    """Alerts from the first rule engine mixed synthetic and live data and fired on the whole city as an 'area'. None was
    ever triaged by a person; they are closed with a note so the new engine starts clean, and the rows stay for the record."""
    note = [{"by": "system", "status": "cleared", "note": "Superseded by rule engine v2: live data only, sub-city areas only.", "at": "2026-11-07T00:00:00+00:00"}]
    await c.execute("UPDATE alerts SET status='cleared', notes=notes || $1::jsonb, updated_at=now() WHERE status='open' AND group_key IS NULL", note)


async def _m_review_reasons(c: asyncpg.Connection) -> None:
    await c.execute("UPDATE analyses SET review_reasons = raw->'review_reasons' WHERE raw ? 'review_reasons' AND jsonb_typeof(raw->'review_reasons')='array'")
    await c.execute("UPDATE analyses SET sarcasm = (raw->'extract'->>'sarcasm')::boolean WHERE raw->'extract' ? 'sarcasm' AND sarcasm IS NULL")


async def _m_drop_doubled_headlines(c: asyncpg.Connection) -> None:
    """Google News repeats the headline as its description; the parser kept both ("X - Pub X Pub"). Parser fixed; old rows cleaned."""
    rows = await c.fetch("SELECT id, content_text FROM records WHERE source_id='google-news-rss' AND NOT synthetic")
    for r in rows:
        text = r["content_text"]
        head, sep, _ = text.partition(" - ")
        if not sep or len(head) < 12:
            continue
        half = text.rfind(head[:40])
        if half > 0 and abs(len(text[half:]) - len(text[:half])) <= 12:  # "X - Pub X Pub": the two halves differ only by " - "
            await c.execute("UPDATE records SET content_text=$2 WHERE id=$1", r["id"], text[:half].strip())


async def _m_mark_mixed_rows(c: asyncpg.Connection) -> None:
    """Summaries and reports written before live and demo data were separated drew on both, so they are marked as such, out of live views."""
    await c.execute("UPDATE summaries SET data_scope='all' WHERE evidence_hash IS NULL")
    await c.execute("UPDATE reports SET data_scope='all' WHERE generated_by IS NULL")


async def _m_hash_account_ids(c: asyncpg.Connection) -> None:
    """Mastodon ids held account names. Hash them, leaving a stub's own marker alone; the feed computes the same value on the next run."""
    for r in await c.fetch(
        "SELECT id, source_record_id FROM records WHERE source_id IN ('mastodon-public','bluesky-public') AND source_record_id NOT LIKE 'h:%' AND source_record_id NOT LIKE 'purged:%'"
    ):
        await c.execute("UPDATE records SET source_record_id=$2 WHERE id=$1", r["id"], anon_id(r["source_record_id"]))


MIGRATIONS = [
    ("2026-11-07-gold", _m_gold_to_table),
    ("2026-11-07-alert-engine-v2", _m_close_prev_engine_alerts),
    ("2026-11-07-review-reasons", _m_review_reasons),
    ("2026-11-07-doubled-headlines", _m_drop_doubled_headlines),
    ("2026-11-07-mark-mixed-rows", _m_mark_mixed_rows),
    ("2026-11-07-hash-account-ids", _m_hash_account_ids),
]


async def migrate() -> list[str]:
    done = list(await setting("migrations", []) or [])
    applied = []
    for name, fn in MIGRATIONS:
        if name in done:
            continue
        async with transaction() as c:
            await fn(c)
        done.append(name)
        applied.append(name)
        await set_setting("migrations", done)
    return applied
