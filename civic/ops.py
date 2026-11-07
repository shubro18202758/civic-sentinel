"""Backups and restore drills (PRD NFR: recoverability). Uses pg_dump and psql in the database container, or from PATH when no container is configured."""

from __future__ import annotations

import asyncio
import datetime as dt
import gzip
import json
import logging
import os
from urllib.parse import urlparse

from . import config, db

log = logging.getLogger("civic.ops")
CORE_TABLES = ("records", "analyses", "reviews", "alerts", "summaries", "reports", "users", "audit_log", "gazetteer", "sources", "gold_labels")


def _dsn_parts() -> tuple[str, str]:
    p = urlparse(config.DSN)
    return (p.username or "civic"), (p.path.lstrip("/") or "civic")


def _pg_cmd(tool: str, *args: str, user: str | None = None, stdin: bool = False) -> list[str]:
    """The tool inside the database container, or from PATH against the DSN's host (the password comes from _pg_env)."""
    if config.PG_CONTAINER:
        return ["docker", "exec", *(["-i"] if stdin else []), config.PG_CONTAINER, tool, *(["-U", user] if user else []), *args]
    p = urlparse(config.DSN)
    return [tool, "-h", p.hostname or "127.0.0.1", "-p", str(p.port or 5432), *(["-U", user] if user else []), *args]


def _pg_env() -> dict[str, str]:
    env = dict(os.environ)
    password = urlparse(config.DSN).password
    if password and not config.PG_CONTAINER:
        env["PGPASSWORD"] = password
    return env


async def table_counts(database: str | None = None) -> dict[str, int]:
    return {t: int(await db.fetchval(f"SELECT count(*) FROM {t}")) for t in CORE_TABLES}  # noqa: S608 - fixed table names


async def run_backup() -> dict:
    """pg_dump to a gzip file with a manifest of row counts, then rotation. Never leaves the machine by itself: see docs/RUNBOOK.md for off-site copies."""
    user, database = _dsn_parts()
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = config.BACKUP_DIR / f"civic-{stamp}.sql.gz"
    counts = await table_counts()
    proc = await asyncio.create_subprocess_exec(
        *_pg_cmd("pg_dump", "-d", database, "--no-owner", "--no-privileges", user=user), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=_pg_env()
    )
    size = 0
    with gzip.open(path, "wb", compresslevel=6) as gz:
        while chunk := await proc.stdout.read(1 << 20):
            gz.write(chunk)
            size += len(chunk)
    err = (await proc.stderr.read()).decode(errors="replace")[:400]
    code = await proc.wait()
    if code != 0 or size < 1000:
        path.unlink(missing_ok=True)
        result = {"ok": False, "error": err or f"pg_dump exited {code}", "at": stamp}
        await db.set_setting("last_backup", result)
        return result
    path.with_suffix("").with_suffix(".manifest.json").write_text(json.dumps({"counts": counts, "created": stamp, "database": database}))
    path.chmod(0o600)
    removed = _rotate()
    result = {"ok": True, "file": path.name, "bytes": path.stat().st_size, "sql_bytes": size, "at": dt.datetime.now(dt.timezone.utc).isoformat(), "rotated": removed, "counts": counts}
    await db.set_setting("last_backup", result)
    log.info("backup %s (%d bytes)", path.name, result["bytes"])
    return result


def _rotate() -> int:
    files = sorted(config.BACKUP_DIR.glob("civic-*.sql.gz"))
    old = files[: -config.BACKUP_KEEP] if len(files) > config.BACKUP_KEEP else []
    for f in old:
        f.unlink(missing_ok=True)
        f.with_suffix("").with_suffix(".manifest.json").unlink(missing_ok=True)
    return len(old)


def list_backups() -> list[dict]:
    if not config.BACKUP_DIR.exists():
        return []
    return [
        {"file": f.name, "bytes": f.stat().st_size, "created": dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat()}
        for f in sorted(config.BACKUP_DIR.glob("*.sql.gz"), reverse=True)
    ]


async def _psql(database: str, sql: str, *, user: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *_pg_cmd("psql", "-d", database, "-At", "-v", "ON_ERROR_STOP=1", "-c", sql, user=user), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=_pg_env()
    )
    out, _ = await proc.communicate()
    return proc.returncode, out.decode(errors="replace").strip()


async def restore_drill(backup: str | None = None) -> dict:
    """Restores the latest backup into a throw-away database, compares row counts with the backup's manifest, and drops it. The live database is not touched."""
    files = sorted(config.BACKUP_DIR.glob("civic-*.sql.gz"))
    path = config.BACKUP_DIR / backup if backup else (files[-1] if files else None)
    if path is None or not path.exists() or path.parent.resolve() != config.BACKUP_DIR.resolve():
        return await _drill_result({"ok": False, "error": "no such backup"})
    admin = config.PG_ADMIN_USER
    maintenance = admin if config.PG_CONTAINER else "postgres"
    target = "civic_restore_drill_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S")
    started = dt.datetime.now(dt.timezone.utc)
    code, out = await _psql(maintenance, f"CREATE DATABASE {target}", user=admin)
    if code != 0:
        return await _drill_result({"ok": False, "error": f"could not create the drill database: {out[:300]}"})
    result: dict = {"backup": path.name, "database": target}
    try:
        proc = await asyncio.create_subprocess_exec(
            *_pg_cmd("psql", "-d", target, "-q", "-v", "ON_ERROR_STOP=1", user=admin, stdin=True),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            env=_pg_env(),
        )

        async def feed() -> None:
            with gzip.open(path, "rb") as gz:
                while chunk := gz.read(1 << 20):
                    proc.stdin.write(chunk)
                    await proc.stdin.drain()
            proc.stdin.close()

        _, err = await asyncio.gather(feed(), proc.stderr.read())
        code = await proc.wait()
        if code != 0:
            result |= {"ok": False, "error": err.decode(errors="replace")[:400]}
            return result
        manifest_path = path.with_suffix("").with_suffix(".manifest.json")
        expected = json.loads(manifest_path.read_text())["counts"] if manifest_path.exists() else {}
        restored = {}
        mismatches = {}
        for t in CORE_TABLES:
            code, out = await _psql(target, f"SELECT count(*) FROM {t}", user=admin)
            restored[t] = int(out) if code == 0 and out.isdigit() else None
            # The dump runs just after the manifest is counted, so a busy table may hold a few more rows; fewer means loss.
            if t in expected and (restored[t] is None or restored[t] < expected[t]):
                mismatches[t] = {"manifest": expected[t], "restored": restored[t]}
        result |= {"ok": not mismatches, "restored": restored, "mismatches": mismatches, "seconds": round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1)}
    finally:
        await _psql(maintenance, f"DROP DATABASE IF EXISTS {target}", user=admin)
    return await _drill_result(result)


async def _drill_result(result: dict) -> dict:
    """Every outcome is recorded, a failed drill above all: it is what the Administration page has to show."""
    result["at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    await db.set_setting("last_restore_drill", result)
    return result
