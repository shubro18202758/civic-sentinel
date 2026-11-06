from __future__ import annotations
import json, asyncio
from pathlib import Path
from typing import Any
import asyncpg
from . import config

_pool: asyncpg.Pool | None = None
_lock = asyncio.Lock()

async def _init_conn(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")

async def pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        async with _lock:
            if _pool is None:
                _pool = await asyncpg.create_pool(config.DSN, min_size=1, max_size=8, init=_init_conn)
    return _pool

async def close() -> None:
    global _pool
    if _pool is not None:
        await _pool.close(); _pool = None

async def init_schema() -> None:
    sql = (Path(__file__).parent / "schema.sql").read_text()
    p = await pool()
    async with p.acquire() as c:
        await c.execute(sql)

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

async def audit(actor: str | None, action: str, target: str | None = None, detail: dict | None = None) -> None:
    await execute("INSERT INTO audit_log(actor, action, target, detail) VALUES ($1,$2,$3,$4)", actor, action, target, detail or {})

async def setting(key: str, default: Any = None) -> Any:
    v = await fetchval("SELECT value FROM settings WHERE key=$1", key)
    return default if v is None else v

async def set_setting(key: str, value: Any) -> None:
    await execute("INSERT INTO settings(key,value) VALUES ($1,$2) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", key, value)

def vec(v: list[float] | None) -> str | None:
    return None if v is None else "[" + ",".join(f"{x:.6f}" for x in v) + "]"
