"""FastAPI application: authorised API, audit trail, dashboard static files and the background scheduler."""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import hashlib
import io
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, analytics, annotation, auth, config, db, emerging, geoutil, ingest, metrics, nlp, notify, ops, reports, scope, taxonomy
from .auth import current_user, ensure_demo_users, hash_password, make_token, perms_of, require
from .logging_setup import configure as configure_logging
from .models_client import decider, embedder, generator
from .scope import DATA_SCOPES, Scope, using

log = logging.getLogger("civic.api")
scheduler = AsyncIOScheduler(timezone=config.TIMEZONE)
_jobs_running: set[str] = set()
_jobs_last: dict[str, dict] = {}
_background: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _guarded(name: str, coro_fn, *a, **kw):
    """One instance per job; a failure is recorded and logged, never raised into the scheduler."""
    if name in _jobs_running:
        return {"skipped": f"{name} already running"}
    _jobs_running.add(name)
    started = time.monotonic()
    try:
        with using(await scope.job_scope()):
            result = await coro_fn(*a, **kw)
        _jobs_last[name] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "ok": True, "seconds": round(time.monotonic() - started, 1)}
        return result
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", name)
        _jobs_last[name] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(), "ok": False, "error": str(e)[:200]}
        return {"error": str(e)[:200]}
    finally:
        _jobs_running.discard(name)


async def job_ingest():
    return await _guarded("ingest", ingest.run_all)


ANALYZE_BATCH = 24


async def _analyze_in_batches(limit: int) -> int:
    """Small batches, newest first, so that a post arriving during a large backfill waits for one batch and not for the whole queue."""
    total = 0
    while total < limit:
        done = await nlp.analyze_pending(min(ANALYZE_BATCH, limit - total))
        total += done
        if done == 0:
            break
    return total


async def job_analyze():
    return await _guarded("analyze", _analyze_in_batches, 300)


async def job_trends():
    em = await _guarded("emerging", emerging.compute_emerging)
    out = await _guarded("alerts", analytics.run_alerts)
    return {"alerts": out, "emerging": em}


async def _reanalyze_all(scope_name: str, limit: int) -> int:
    if scope_name == "rules":
        return await nlp.reapply_rules(limit)
    total = last = 0
    while total < limit:
        done, last = await nlp.reanalyze(scope_name, min(100, limit - total), last)
        total += done
        if done == 0:
            break
    return total


async def job_reanalyze(scope_name: str = "stale", limit: int = 500):
    return await _guarded("reanalyze", _reanalyze_all, scope_name, limit)


async def job_summaries():
    return await _guarded("summaries", analytics.refresh_summaries, 7)


async def job_retention():
    return await _guarded("retention", ingest.purge_expired)


async def job_report(period: str):
    return await _guarded(f"report-{period}", reports.generate_report, period)


async def job_backup():
    return await _guarded("backup", ops.run_backup)


async def job_heartbeat():
    await db.execute("INSERT INTO heartbeats(ts) VALUES (now()) ON CONFLICT DO NOTHING")
    await db.execute("DELETE FROM heartbeats WHERE ts < now() - interval '90 days'")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    if config.IS_PROD and (problems := config.production_problems()):
        raise RuntimeError("Refusing to start in production: " + "; ".join(problems))
    await db.init_schema()
    await taxonomy.refresh(force=True)
    await ingest.ensure_sources()
    await analytics.ensure_rules()
    await ensure_demo_users()
    await auth.retire_demo_accounts()
    await ingest.load_gazetteer()
    if config.SCHEDULER:
        common = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 300}
        scheduler.add_job(job_ingest, "interval", minutes=config.INGEST_EVERY_MIN, id="ingest", **common)
        scheduler.add_job(job_analyze, "interval", minutes=config.ANALYZE_EVERY_MIN, id="analyze", **common)
        scheduler.add_job(job_trends, "interval", minutes=config.TRENDS_EVERY_MIN, id="trends", **common)
        scheduler.add_job(job_summaries, "interval", minutes=config.SUMMARY_EVERY_MIN, id="summaries", next_run_time=dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=2), **common)
        scheduler.add_job(job_retention, "interval", hours=6, id="retention", **common)
        scheduler.add_job(job_heartbeat, "interval", minutes=5, id="heartbeat", next_run_time=dt.datetime.now(dt.timezone.utc), **common)
        hour = config.REPORT_DAILY_HOUR
        scheduler.add_job(job_report, CronTrigger(hour=hour, minute=0, timezone=config.TIMEZONE), args=["daily"], id="report-daily", **common)
        scheduler.add_job(job_report, CronTrigger(day_of_week="mon", hour=hour, minute=15, timezone=config.TIMEZONE), args=["weekly"], id="report-weekly", **common)
        scheduler.add_job(job_report, CronTrigger(day=1, hour=hour, minute=30, timezone=config.TIMEZONE), args=["monthly"], id="report-monthly", **common)
        scheduler.add_job(job_backup, CronTrigger(hour=2, minute=30, timezone=config.TIMEZONE), id="backup", **common)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)
    await db.close()


app = FastAPI(
    title="Civic Sentinel",
    version=__version__,
    lifespan=lifespan,
    docs_url="/api/docs" if config.PUBLIC_DOCS else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if config.PUBLIC_DOCS else None,
)


def _tile_host() -> str:
    m = re.match(r"https?://([^/]+)", config.TILE_URL or "")
    return (" https://" + m.group(1)) if m else ""


CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; object-src 'none'; "
    f"img-src 'self' data: blob:{_tile_host()}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@app.middleware("http")
async def http_mw(request: Request, call_next):
    started = time.monotonic()
    request_id = uuid.uuid4().hex[:12]
    path = request.url.path
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > config.MAX_UPLOAD_MB * 1024 * 1024:
        return JSONResponse({"detail": f"request larger than {config.MAX_UPLOAD_MB} MB"}, status_code=413)
    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001 - keep the headers, metrics and audit below for the failure too
        log.exception("unhandled error", extra={"method": request.method, "path": path, "request_id": request_id})
        response = JSONResponse({"detail": "Internal error; the operator can find it in the service log.", "request_id": request_id}, status_code=500)
    elapsed = time.monotonic() - started
    route = getattr(request.scope.get("route"), "path", "unmatched")
    metrics.observe(request.method, route, response.status_code, elapsed)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if not path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = CSP
    if config.env("CIVIC_TLS_TERMINATED", ""):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    user = getattr(request.state, "user", None)
    if user and request.method in ("POST", "PUT", "DELETE", "PATCH") and path.startswith("/api/") and path != "/api/auth/login":
        await db.audit(user, f"http.{request.method} {route}", None, {"status": response.status_code, "ip": request.client.host if request.client else None, "request_id": request_id})
    if response.status_code >= 500 or elapsed > 3:
        log.warning("slow or failed request", extra={"method": request.method, "path": route, "status": response.status_code, "ms": round(elapsed * 1000), "user": user, "request_id": request_id})
    return response


class _BodyTooLarge(Exception):
    pass


class BodyLimit:
    """Counts bytes as they arrive, so a chunked request with no Content-Length cannot exceed the limit either.
    Body parsers turn any read failure into their own 400, so whatever the application answers to the interrupted read is replaced with the 413."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        limit = config.MAX_UPLOAD_MB * 1024 * 1024
        seen = 0
        tripped = False

        async def counted():
            nonlocal seen, tripped
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    tripped = True
                    raise _BodyTooLarge
            return message

        async def guarded(message):
            if not tripped:
                await send(message)

        try:
            await self.inner(scope, counted, guarded)
        except _BodyTooLarge:
            pass
        if tripped:
            await JSONResponse({"detail": f"request larger than {config.MAX_UPLOAD_MB} MB"}, status_code=413)(scope, receive, send)


app.add_middleware(BodyLimit)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal error; the operator can find it in the service log."}, status_code=500)


@app.exception_handler(ValueError)
async def bad_value(request: Request, exc: ValueError):
    return JSONResponse({"detail": str(exc)[:300]}, status_code=422)


# --- scope helpers ---------------------------------------------------------------------------------------------------
def scope_for(user: dict, data: str = "live") -> Scope:
    """Department users are restricted to their department's categories in every analytic query; an unassigned one sees nothing."""
    cats = None
    if user["role"] == "department_user":
        cats = tuple(taxonomy.departments().get(user.get("department") or "", ()))
    return Scope(data=data if data in DATA_SCOPES else "live", categories=cats)


def _can(user: dict, permission: str) -> bool:
    return user["role"] in auth.PERMISSIONS[permission]


def _window(days: float | None, date_from: str | None, date_to: str | None) -> scope.Window:
    return scope.parse_window(days, date_from, date_to)


# --- public --------------------------------------------------------------------------------------------------------
class Login(BaseModel):
    username: str = Field(max_length=120)
    password: str = Field(max_length=500)


@app.post("/api/auth/login")
async def login(body: Login, request: Request):
    """Sign in. Failed attempts are audited, lock the account after five tries and throttle the address."""
    ip = request.client.host if request.client else "unknown"
    u = await auth.authenticate(body.username, body.password, ip)
    return {
        "token": make_token(u["username"], u["role"], u["department"]),
        "user": {"username": u["username"], "role": u["role"], "department": u["department"], "must_change_password": u["must_change_password"], "permissions": perms_of(u["role"])},
    }


@app.get("/api/meta")
async def meta():
    """Public page settings: product name, whether demo accounts exist, map tiles. No data."""
    return {
        "name": "Civic Sentinel",
        "version": __version__,
        "env": config.ENV,
        "demo_users": config.DEMO_USERS,
        "tile_url": config.TILE_URL,
        "tile_attribution": config.TILE_ATTRIBUTION,
        "disclaimer": "Online feedback is not a representative poll of Rajkot residents.",
    }


_health_cache: tuple[float, dict | None] = (0.0, None)


async def _health_detail() -> dict:
    global _health_cache
    if time.monotonic() - _health_cache[0] < 15 and _health_cache[1]:
        models = _health_cache[1]
    else:
        d, g, e = await asyncio.gather(decider.health(), generator.health(), embedder.health())
        models = {"decider": d, "generator": g, "embeddings": e}
        _health_cache = (time.monotonic(), models)
    last = await db.fetchval("SELECT max(last_run) FROM sources")
    pending = await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL")
    stale = await db.fetchval("SELECT count(*) FROM analyses WHERE model_versions->>'prompt' IS DISTINCT FROM $1", nlp.prompt_version())
    failures = await db.fetchval("SELECT count(*) FROM analysis_failures")
    return {
        "status": "ok" if all(m.get("ready") for m in models.values()) else "degraded",
        "db": True,
        "models": models,
        "prompt_version": nlp.prompt_version(),
        "stale_analyses": stale,
        "last_ingest": last.isoformat() if last else None,
        "pending_analysis": pending,
        "analysis_failures": failures,
        "jobs_running": sorted(_jobs_running),
        "jobs_last": _jobs_last,
        "uptime_s": round(time.time() - metrics.STARTED),
        "last_backup": await db.setting("last_backup"),
        "last_restore_drill": await db.setting("last_restore_drill"),
        "env": config.ENV,
        "version": __version__,
    }


@app.get("/api/health")
async def health(request: Request):
    """Liveness for anyone; model, backlog and job detail for a signed-in user."""
    try:
        await db.fetchval("SELECT 1")
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    try:
        await current_user(request)
    except HTTPException:
        return {"status": "ok"}
    return await _health_detail()


# --- session --------------------------------------------------------------------------------------------------------
@app.get("/api/me")
async def me(user=Depends(current_user)):
    """The signed-in user and what their role permits; the dashboard shows only what the server would allow."""
    row = await db.fetchrow("SELECT must_change_password FROM users WHERE username=$1", user["username"])
    return user | {"permissions": perms_of(user["role"]), "must_change_password": row["must_change_password"]}


class ChangePassword(BaseModel):
    current_password: str = Field(max_length=500)
    new_password: str = Field(max_length=500)


@app.post("/api/auth/change-password")
async def change_password(body: ChangePassword, request: Request, user=Depends(current_user)):
    """Change your own password. Existing sessions end, so sign in again afterwards."""
    u = await db.fetchrow("SELECT password_hash FROM users WHERE username=$1", user["username"])
    if not auth.verify_password(body.current_password, u["password_hash"]):
        await db.audit(user["username"], "password.change_failed")
        raise HTTPException(403, "the current password is wrong")
    if problem := auth.password_problem(body.new_password, user["username"]):
        raise HTTPException(422, problem)
    await db.execute("UPDATE users SET password_hash=$2, must_change_password=FALSE, password_changed_at=now() WHERE username=$1", user["username"], hash_password(body.new_password))
    await db.audit(user["username"], "password.changed")
    return {"ok": True}


# --- dashboards -----------------------------------------------------------------------------------------------------
@app.get("/api/overview")
async def overview(days: float | None = None, date_from: str | None = None, date_to: str | None = None, data: str = "live", user=Depends(require("dashboards"))):
    """Citywide numbers for a window, each with its denominator. Department users get their department's."""
    with using(scope_for(user, data)):
        return await analytics.overview(_window(days, date_from, date_to))


@app.get("/api/geo")
async def geo(days: float | None = None, date_from: str | None = None, date_to: str | None = None, category: str | None = None, data: str = "live", user=Depends(require("dashboards"))):
    """Located reports per place and ward, the coverage behind them and any uploaded ward polygons."""
    with using(scope_for(user, data)):
        return await analytics.geo(_window(days, date_from, date_to), category or None)


@app.get("/api/gazetteer")
async def gazetteer(user=Depends(require("dashboards"))):
    """The geographic directory locations are resolved against."""
    return [dict(r) for r in await db.fetch("SELECT id,name,name_gu,name_hi,kind,lat,lon,approx,ward FROM gazetteer ORDER BY kind,name")]


@app.get("/api/taxonomy")
async def get_taxonomy(user=Depends(require("dashboards"))):
    """Civic categories, issue types, departments and the fixed label sets used across the system."""
    await taxonomy.refresh()
    return taxonomy.document() | {
        "intents": list(config.INTENTS),
        "sentiments": list(config.SENTIMENTS),
        "languages": config.LANGUAGES,
        "content_types": config.CONTENT_TYPES,
        "review_statuses": config.REVIEW_STATUSES,
        "review_flags": config.REVIEW_FLAGS,
        "severity_levels": config.SEVERITY_LEVELS,
    }


@app.get("/api/emerging")
async def emerging_topics(status: str = "active", limit: int = Query(40, le=200), user=Depends(require("dashboards"))):
    """Emerging topics with the numbers and record ids behind them, ranked by a score shown on the page."""
    with using(scope_for(user)):
        out = await emerging.list_topics(status, limit)
    if not _can(user, "records.read"):
        for t in out:
            t["samples"] = []
    return out


@app.get("/api/trends")
async def trends(days: int = Query(28, ge=7, le=120), data: str = "live", user=Depends(require("dashboards"))):
    """Daily category series, weekly negative share and complaints, posting profile, this week against the baseline."""
    with using(scope_for(user, data)):
        return await emerging.trends(days)


@app.get("/api/departments")
async def departments(days: float | None = None, date_from: str | None = None, date_to: str | None = None, data: str = "live", user=Depends(require("dashboards"))):
    """Per-department volume, change, issue types, areas, uncertain findings, grounded summary and priorities."""
    await taxonomy.refresh()
    only = user.get("department") if user["role"] == "department_user" else None
    if user["role"] == "department_user" and not only:
        return []
    with using(scope_for(user, data)):
        return await analytics.departments(_window(days, date_from, date_to), with_text=_can(user, "records.read"), only=only)


@app.post("/api/departments/{name}/summarize")
async def summarize(name: str, days: float | None = None, date_from: str | None = None, date_to: str | None = None, data: str = "live", user=Depends(require("summaries.generate"))):
    """Regenerate one department's grounded summary now."""
    if name not in taxonomy.departments():
        raise HTTPException(404, "unknown department")
    with using(Scope(data=data if data in DATA_SCOPES else "live")):
        out = await analytics.department_summary(name, _window(days, date_from, date_to), force=True)
    await db.audit(user["username"], "summary.generate", name, {"grounding": out.get("grounding")})
    return out


# --- records --------------------------------------------------------------------------------------------------------
def _rec(r) -> dict:
    d = dict(r)
    for k in ("published_at", "ingested_at", "analyzed_at", "retention_expiry"):
        if d.get(k):
            d[k] = d[k].isoformat()
    for k in ("embedding", "raw", "content_hash", "lang_hint", "author_ref"):
        d.pop(k, None)
    rejected = set(d.pop("loc_rejected", None) or [])
    added = d.pop("loc_added", None) or []
    if d.get("locations") is not None or added:
        known = {x.get("entity_id") for x in d.get("locations") or []}
        d["locations"] = [x for x in d.get("locations") or [] if x.get("entity_id") not in rejected] + [x for x in added if x["entity_id"] not in known]
    c = d.get("corrected") or {}
    d["effective"] = {k: c.get(k, d.get(k)) for k in ("primary_category", "sentiment", "intent", "issue_type", "language", "location_method")}
    return d


CONFIDENCE_SQL = "LEAST(a.sentiment_p, a.intent_p, (a.categories->0->>'p')::real)"
REC_SQL = f"""SELECT r.id, r.source_id, r.source_record_id, r.source_url, r.published_at, r.ingested_at, r.content_text, r.synthetic, r.retention_expiry, r.metadata,
  a.language, a.language_p, a.script, a.romanized, a.relevant, a.relevance_p, a.primary_category, a.categories, a.intent, a.intent_p, a.sentiment, a.sentiment_p, a.issue_type, a.issue_type_p, a.content_type, a.content_type_p, a.sarcasm,
  a.sentiment_target, a.severity, a.severity_p, a.summary_en, a.key_phrases, a.locations, a.location_method, a.is_duplicate, a.dedupe_cluster, a.dedupe_method, a.model_versions, a.analyzed_at, a.review_reasons, {CONFIDENCE_SQL} AS confidence,
  COALESCE(rs.review_status,'pending') AS review_status, rs.corrected, COALESCE(rs.flags,'[]'::jsonb) AS flags,
  (SELECT jsonb_agg(rl.entity_id) FROM record_locations rl WHERE rl.record_id=r.id AND rl.status='rejected') AS loc_rejected,
  (SELECT jsonb_agg(jsonb_build_object('mention', g.name, 'entity_id', g.id, 'name', g.name, 'kind', g.kind, 'method', 'human', 'confidence', 1, 'lat', g.lat, 'lon', g.lon))
     FROM record_locations rl JOIN gazetteer g ON g.id=rl.entity_id WHERE rl.record_id=r.id AND rl.status='added') AS loc_added
  FROM records r LEFT JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id WHERE r.deleted_at IS NULL"""
SORTS = {
    "newest": "COALESCE(r.published_at, r.ingested_at) DESC NULLS LAST, r.id DESC",
    "oldest": "COALESCE(r.published_at, r.ingested_at) ASC NULLS LAST, r.id ASC",
    "least_confident": f"{CONFIDENCE_SQL} ASC NULLS LAST, r.id DESC",
    "most_severe": "a.severity DESC NULLS LAST, r.id DESC",
}


def _filters(
    user: dict,
    *,
    q=None,
    category=None,
    sentiment=None,
    intent=None,
    language=None,
    source=None,
    area=None,
    review_status=None,
    relevant=None,
    w: scope.Window | None = None,
    issue_type=None,
    content_type=None,
    max_confidence=None,
    flag=None,
    cluster=None,
    duplicates=None,
    ids=None,
    data="live",
) -> tuple[str, list]:
    where: list[str] = []
    args: list = []

    def add(cond: str, *vals) -> None:
        for v in vals:
            args.append(v)
            cond = cond.replace("§", f"${len(args)}", 1)
        where.append(cond)

    if q:
        add("r.content_text ILIKE '%' || § || '%'", q)
    if category:
        add("(COALESCE(rs.corrected->>'primary_category', a.primary_category)=§ OR a.categories @> jsonb_build_array(jsonb_build_object('category', §::text)))", category, category)
    if sentiment:
        add("COALESCE(rs.corrected->>'sentiment', a.sentiment)=§", sentiment)
    if intent:
        add("COALESCE(rs.corrected->>'intent', a.intent)=§", intent)
    if language:
        add("COALESCE(rs.corrected->>'language', a.language)=§", language)
    if source:
        add("r.source_id=§", source)
    if issue_type:
        add("COALESCE(rs.corrected->>'issue_type', a.issue_type)=§", issue_type)
    if content_type:
        add("a.content_type=§", content_type)
    if area:
        add(
            "EXISTS (SELECT 1 FROM record_locations rl JOIN gazetteer g ON g.id=rl.entity_id WHERE rl.record_id=r.id AND rl.status<>'rejected' AND (g.id=§ OR g.name ILIKE '%' || § || '%'))",
            area,
            area,
        )
    if review_status:
        add("COALESCE(rs.review_status,'pending')=§", review_status)
    if relevant is not None:
        add("((COALESCE(a.relevant,false) OR COALESCE(rs.review_status,'') IN ('relevant','corrected')) AND COALESCE(rs.review_status,'pending') NOT IN ('irrelevant','excluded'))=§", relevant)
    if max_confidence is not None:
        add(f"{CONFIDENCE_SQL} <= §", float(max_confidence))
    if flag:
        add("rs.flags @> jsonb_build_array(§::text)", flag)
    if cluster is not None:
        add("a.dedupe_cluster=§", int(cluster))
    if duplicates is not None:
        add("COALESCE(a.is_duplicate,false)=§", duplicates)
    if ids:
        add("r.id = ANY(§::bigint[])", [int(i) for i in str(ids).split(",") if i.strip().isdigit()][:200])
    if w is not None:
        add("COALESCE(r.published_at, r.ingested_at) > § AND COALESCE(r.published_at, r.ingested_at) <= §", w.start, w.end)
    if data == "live":
        where.append("NOT r.synthetic")
    elif data == "synthetic":
        where.append("r.synthetic")
    if user["role"] == "department_user":
        cats = list(taxonomy.departments().get(user.get("department") or "", []))
        add(
            "(COALESCE(rs.corrected->>'primary_category', a.primary_category) = ANY(§) OR EXISTS (SELECT 1 FROM jsonb_array_elements(a.categories) c WHERE c->>'category' IS DISTINCT FROM a.primary_category AND c->>'category' = ANY(§)))",
            cats,
            cats,
        )
    return (" AND " + " AND ".join(where)) if where else "", args


@app.get("/api/records")
async def records(
    q: str | None = None,
    category: str | None = None,
    sentiment: str | None = None,
    intent: str | None = None,
    language: str | None = None,
    source: str | None = None,
    area: str | None = None,
    review_status: str | None = None,
    relevant: bool | None = None,
    days: float | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    issue_type: str | None = None,
    content_type: str | None = None,
    max_confidence: float | None = None,
    flag: str | None = None,
    cluster: int | None = None,
    duplicates: bool | None = None,
    ids: str | None = None,
    sort: str = "newest",
    data: str = "live",
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=500),
    user=Depends(require("records.read")),
):
    """Searchable, filterable record table with every prediction and its probability. Department users see their categories only."""
    w = _window(days, date_from, date_to) if (days or date_from or date_to) else None
    where, args = _filters(
        user,
        q=q,
        category=category,
        sentiment=sentiment,
        intent=intent,
        language=language,
        source=source,
        area=area,
        review_status=review_status,
        relevant=relevant,
        w=w,
        issue_type=issue_type,
        content_type=content_type,
        max_confidence=max_confidence,
        flag=flag,
        cluster=cluster,
        duplicates=duplicates,
        ids=ids,
        data=data,
    )
    order = SORTS.get(sort, SORTS["newest"])
    total = await db.fetchval(
        f"SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id WHERE r.deleted_at IS NULL {where}", *args
    )
    rows = await db.fetch(f"{REC_SQL} {where} ORDER BY {order} LIMIT {int(size)} OFFSET {int((page - 1) * size)}", *args)
    return {"items": [_rec(r) for r in rows], "total": total, "page": page, "size": size}


async def _visible_record(rid: int, user: dict):
    where, args = _filters(user, data="all")
    args.append(rid)
    r = await db.fetchrow(f"{REC_SQL} {where} AND r.id=${len(args)}", *args)
    if not r:
        raise HTTPException(404, "no such record, or it is outside your department")
    return r


@app.get("/api/records/{rid}")
async def record(rid: int, user=Depends(require("records.read"))):
    """One record: full text, predictions, locations with review state, provenance, similar records, review history."""
    r = await _visible_record(rid, user)
    d = _rec(r)
    revs = await db.fetch("SELECT id, reviewer, review_status, changes, note, created_at FROM reviews WHERE record_id=$1 ORDER BY created_at DESC", rid)
    d["reviews"] = [dict(x) | {"created_at": x["created_at"].isoformat()} for x in revs]
    d["location_reviews"] = [
        dict(x) | {"verified_at": x["verified_at"].isoformat() if x["verified_at"] else None}
        for x in await db.fetch(
            "SELECT rl.entity_id, g.name, g.kind, rl.method, rl.confidence, rl.status, rl.verified_by, rl.verified_at FROM record_locations rl JOIN gazetteer g ON g.id=rl.entity_id WHERE rl.record_id=$1 ORDER BY g.name",
            rid,
        )
    ]
    cats = list(taxonomy.departments().get(user.get("department") or "", [])) if user["role"] == "department_user" else None
    sim = await db.fetch(
        """SELECT b.record_id AS id, r.content_text, 1 - (b.embedding <=> a.embedding) AS score FROM analyses a JOIN analyses b ON b.record_id<>a.record_id JOIN records r ON r.id=b.record_id LEFT JOIN record_review_state brs ON brs.record_id=b.record_id
           WHERE a.record_id=$1 AND a.embedding IS NOT NULL AND b.embedding IS NOT NULL AND r.deleted_at IS NULL AND r.synthetic=$2 AND ($3::text[] IS NULL OR COALESCE(brs.corrected->>'primary_category', b.primary_category) = ANY($3)) ORDER BY b.embedding <=> a.embedding LIMIT 5""",
        rid,
        bool(d.get("synthetic")),
        cats,
    )
    d["similar"] = [{"id": s["id"], "content_text": s["content_text"][:200], "score": round(float(s["score"]), 3)} for s in sim]
    if d.get("dedupe_cluster"):
        d["cluster_size"] = await db.fetchval("SELECT count(*) FROM analyses WHERE dedupe_cluster=$1", d["dedupe_cluster"])
    if _can(user, "review"):
        d["model_answers"] = await db.fetchval("SELECT raw FROM analyses WHERE record_id=$1", rid)
    await db.audit(user["username"], "record.view", str(rid))
    return d


class Review(BaseModel):
    review_status: str
    primary_category: str | None = None
    issue_type: str | None = None
    sentiment: str | None = None
    intent: str | None = None
    language: str | None = None
    flags: list[str] | None = None
    note: str = Field("", max_length=2000)


def _check_review(body: Review, current_category: str | None) -> dict:
    if body.review_status not in config.REVIEW_STATUSES:
        raise HTTPException(422, "unknown review status")
    changes: dict = {}
    if body.primary_category:
        if body.primary_category not in taxonomy.categories():
            raise HTTPException(422, "unknown category")
        changes["primary_category"] = body.primary_category
    category = body.primary_category or current_category
    if body.issue_type:
        if body.issue_type not in taxonomy.issue_types().get(category or "", {}):
            raise HTTPException(422, "that issue type does not belong to the record's category")
        changes["issue_type"] = body.issue_type
    if body.sentiment:
        if body.sentiment not in config.SENTIMENTS:
            raise HTTPException(422, "unknown sentiment")
        changes["sentiment"] = body.sentiment
    if body.intent:
        if body.intent not in config.INTENTS:
            raise HTTPException(422, "unknown intent")
        changes["intent"] = body.intent
    if body.language:
        if body.language not in config.LANGUAGES:
            raise HTTPException(422, "unknown language")
        changes["language"] = body.language
    if body.review_status in ("relevant", "corrected") and category in (None, taxonomy.NOT_CIVIC):
        raise HTTPException(422, "a civic record needs a civic category: choose one")
    if body.flags is not None:
        bad = set(body.flags) - set(config.REVIEW_FLAGS)
        if bad:
            raise HTTPException(422, f"unknown flag: {', '.join(sorted(bad))}")
    return changes


@app.post("/api/records/{rid}/review")
async def review(rid: int, body: Review, user=Depends(require("review"))):
    """Mark a finding and correct its labels. Originals stay; the correction overrides in every count and is measured against the model."""
    row = await _visible_record(rid, user)
    current_cat = (row["corrected"] or {}).get("primary_category", row["primary_category"])
    changes = _check_review(body, current_cat)
    status = body.review_status
    model = {k: row[k] for k in ("primary_category", "sentiment", "intent", "issue_type", "language")}
    if status == "relevant" and any(changes[k] != model.get(k) for k in changes):
        status = "corrected"
    logged = changes | ({"flags": body.flags} if body.flags is not None else {})
    async with db.transaction() as c:
        await c.execute("INSERT INTO reviews(record_id, reviewer, review_status, changes, note) VALUES ($1,$2,$3,$4,$5)", rid, user["username"], status, logged, body.note)
        await c.execute(
            """INSERT INTO record_review_state(record_id, review_status, corrected, flags, updated_at) VALUES ($1,$2,$3,COALESCE($4::jsonb,'[]'::jsonb),now())
               ON CONFLICT (record_id) DO UPDATE SET review_status=EXCLUDED.review_status, corrected=record_review_state.corrected || EXCLUDED.corrected,
               flags=COALESCE($4::jsonb, record_review_state.flags), updated_at=now()""",
            rid,
            status,
            changes,
            body.flags,
        )
    await db.audit(user["username"], "record.review", str(rid), {"status": status, "changes": logged, "note": body.note[:200]})
    return {"ok": True, "review_status": status}


class ClusterReview(BaseModel):
    review_status: str
    flags: list[str] | None = None
    note: str = Field("", max_length=2000)


@app.post("/api/clusters/{cluster}/review")
async def review_cluster(cluster: int, body: ClusterReview, user=Depends(require("review"))):
    """Apply one decision to every copy in a near-duplicate cluster, for example to mark a coordinated burst for verification."""
    if body.review_status not in ("relevant", "irrelevant", "needs_verification", "excluded"):
        raise HTTPException(422, "a cluster can be marked relevant, irrelevant, needs_verification or excluded")
    if body.flags is not None and set(body.flags) - set(config.REVIEW_FLAGS):
        raise HTTPException(422, "unknown flag")
    ids = [r["record_id"] for r in await db.fetch("SELECT record_id FROM analyses WHERE dedupe_cluster=$1", cluster)]
    if not ids:
        raise HTTPException(404, "no such cluster")
    logged = {"cluster": cluster} | ({"flags": body.flags} if body.flags is not None else {})
    async with db.transaction() as c:
        for rid in ids:
            await c.execute("INSERT INTO reviews(record_id, reviewer, review_status, changes, note) VALUES ($1,$2,$3,$4,$5)", rid, user["username"], body.review_status, logged, body.note)
            await c.execute(
                """INSERT INTO record_review_state(record_id, review_status, flags, updated_at) VALUES ($1,$2,COALESCE($3::jsonb,'[]'::jsonb),now())
                   ON CONFLICT (record_id) DO UPDATE SET review_status=EXCLUDED.review_status, flags=COALESCE($3::jsonb, record_review_state.flags), updated_at=now()""",
                rid,
                body.review_status,
                body.flags,
            )
    await db.audit(user["username"], "cluster.review", str(cluster), {"status": body.review_status, "records": len(ids), "note": body.note[:200]})
    return {"ok": True, "records": len(ids)}


class LocationReview(BaseModel):
    entity_id: str = Field(max_length=80)
    action: str
    note: str = Field("", max_length=1000)


@app.post("/api/records/{rid}/locations")
async def review_location(rid: int, body: LocationReview, user=Depends(require("review"))):
    """Confirm or reject a location association, or add one from the directory. A rejected place leaves every map and count."""
    if body.action not in ("confirm", "reject", "add"):
        raise HTTPException(422, "action must be confirm, reject or add")
    row = await _visible_record(rid, user)
    entity = await db.fetchrow("SELECT id, name FROM gazetteer WHERE id=$1", body.entity_id)
    if not entity:
        raise HTTPException(404, "unknown place")
    existing = await db.fetchval("SELECT 1 FROM record_locations WHERE record_id=$1 AND entity_id=$2", rid, body.entity_id)
    if body.action != "add" and not existing:
        raise HTTPException(404, "that place is not associated with this record")
    async with db.transaction() as c:
        if body.action == "add":
            await c.execute(
                """INSERT INTO record_locations(record_id, entity_id, method, confidence, status, verified_by, verified_at) VALUES ($1,$2,'human',1,'added',$3,now())
                   ON CONFLICT (record_id, entity_id) DO UPDATE SET method='human', confidence=1, status='added', verified_by=$3, verified_at=now()""",
                rid,
                body.entity_id,
                user["username"],
            )
        else:
            await c.execute(
                "UPDATE record_locations SET status=$3, verified_by=$4, verified_at=now(), confidence=CASE WHEN $3='confirmed' THEN 1 ELSE confidence END WHERE record_id=$1 AND entity_id=$2",
                rid,
                body.entity_id,
                "confirmed" if body.action == "confirm" else "rejected",
                user["username"],
            )
        kept = await c.fetch("SELECT method, status FROM record_locations WHERE record_id=$1 AND status<>'rejected'", rid)
        method = "human" if any(k["status"] in ("confirmed", "added") for k in kept) else nlp.effective_location_method([dict(k) for k in kept])
        change = {"location": {"entity_id": body.entity_id, "name": entity["name"], "action": body.action}}
        await c.execute("INSERT INTO reviews(record_id, reviewer, review_status, changes, note) VALUES ($1,$2,$3,$4,$5)", rid, user["username"], row["review_status"], change, body.note)
        await c.execute(
            """INSERT INTO record_review_state(record_id, review_status, corrected, updated_at) VALUES ($1,$2,$3,now())
               ON CONFLICT (record_id) DO UPDATE SET corrected=record_review_state.corrected || EXCLUDED.corrected, updated_at=now()""",
            rid,
            row["review_status"],
            {"location_method": method},
        )
    await db.audit(user["username"], "record.location", str(rid), change["location"])
    return {"ok": True, "location_method": method}


@app.get("/api/search")
async def search(q: str = Query(max_length=1000), k: int = Query(20, ge=1, le=100), data: str = "live", user=Depends(require("records.read"))):
    """Meaning-based retrieval across languages, within what the role may read."""
    cats = list(taxonomy.departments().get(user.get("department") or "", [])) if user["role"] == "department_user" else None
    synthetic = {"live": False, "synthetic": True}.get(data)
    return {"items": await nlp.search(q, k, categories=cats, synthetic=synthetic)}


# --- alerts -------------------------------------------------------------------------------------------------------
@app.get("/api/alerts")
async def alerts(status: str = "open", kind: str | None = None, limit: int = Query(200, le=500), user=Depends(require("dashboards"))):
    """Alerts with condition, window, category or area, metrics, confidence, flags and evidence ids."""
    with using(scope_for(user)):
        out = await analytics.list_alerts(status, kind=kind, limit=limit)
    if not _can(user, "admin"):
        for a in out:
            for k in ("failing_feeds", "last_error"):
                (a.get("metrics") or {}).pop(k, None)
    return out


class AlertStatus(BaseModel):
    status: str
    note: str = Field("", max_length=2000)


@app.post("/api/alerts/{aid}/status")
async def alert_status(aid: int, body: AlertStatus, user=Depends(require("alerts.triage"))):
    """Acknowledge, resolve, dismiss or reopen an alert; the verdict feeds the alert-precision metric."""
    if body.status not in ("open", "acknowledged", "resolved", "dismissed"):
        raise HTTPException(422, "unknown alert status")
    note = [{"by": user["username"], "note": body.note, "status": body.status, "at": dt.datetime.now(dt.timezone.utc).isoformat()}]
    r = await db.execute("UPDATE alerts SET status=$2, notes=notes || $3::jsonb, updated_at=now() WHERE id=$1", aid, body.status, note)
    if r.endswith(" 0"):
        raise HTTPException(404, "no such alert")
    await db.audit(user["username"], "alert.status", str(aid), {"status": body.status, "note": body.note[:200]})
    return {"ok": True}


@app.get("/api/alert-rules")
async def alert_rules(user=Depends(require("dashboards"))):
    """The alert rules and their thresholds, readable by everyone so each alert can be understood."""
    await analytics.ensure_rules()
    return [dict(r) for r in await db.fetch("SELECT * FROM alert_rules ORDER BY id")]


class RuleUpdate(BaseModel):
    enabled: bool | None = None
    params: dict | None = None


@app.put("/api/alert-rules/{rid}")
async def put_rule(rid: str, body: RuleUpdate, user=Depends(require("alerts.configure"))):
    """Change a rule's thresholds or switch it off; every change is audited with the old and new values."""
    old = await db.fetchrow("SELECT kind, enabled, params FROM alert_rules WHERE id=$1", rid)
    if not old:
        raise HTTPException(404, "unknown rule")
    if body.params is not None:
        for k, v in body.params.items():
            if k not in old["params"]:
                raise HTTPException(422, f"unknown parameter '{k}' for rule {rid}; known: {', '.join(old['params'])}")
            if isinstance(old["params"][k], bool):
                if not isinstance(v, bool):
                    raise HTTPException(422, f"'{k}' must be true or false")
            elif not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                raise HTTPException(422, f"'{k}' must be a positive number")
            elif k not in ("z_min", "min_ratio", "min_score") and (v < 1 or v != int(v)):
                raise HTTPException(422, f"'{k}' must be a whole number of at least 1")
        await db.execute("UPDATE alert_rules SET params=$2 WHERE id=$1", rid, dict(old["params"]) | body.params)
    if body.enabled is not None:
        await db.execute("UPDATE alert_rules SET enabled=$2 WHERE id=$1", rid, body.enabled)
    await db.audit(user["username"], "alert_rule.update", rid, {"old": {"enabled": old["enabled"], "params": old["params"]}, "new": body.model_dump(exclude_none=True)})
    return {"ok": True}


# --- reports --------------------------------------------------------------------------------------------------------
def _report_meta(r) -> dict:
    return {
        "id": r["id"],
        "period": r["period"],
        "window_from": r["window_from"].isoformat(),
        "window_to": r["window_to"].isoformat(),
        "generated_at": r["generated_at"].isoformat(),
        "data_scope": r["data_scope"],
        "generated_by": r["generated_by"],
    }


@app.get("/api/reports")
async def reports_list(period: str | None = None, data_scope: str | None = None, user=Depends(require("reports.read"))):
    """Stored reports: scheduled daily, weekly and monthly runs, and ones generated on demand."""
    rows = await db.fetch(
        "SELECT id, period, window_from, window_to, generated_at, data_scope, generated_by FROM reports WHERE ($1::text IS NULL OR period=$1) AND ($2::text IS NULL OR data_scope=$2) ORDER BY generated_at DESC LIMIT 100",
        period,
        data_scope,
    )
    return [_report_meta(r) for r in rows]


@app.get("/api/reports-comparison")
async def reports_comparison(user=Depends(require("reports.read"))):
    """Headline numbers of stored reports side by side, for historical comparison. These are citywide, so a department user gets none."""
    if user["role"] == "department_user":
        return {"items": []}
    return await reports.report_series_snapshot()


@app.get("/api/reports/{rid}")
async def report(rid: int, user=Depends(require("reports.read"))):
    """One report as Markdown, cut to what the role may read."""
    r = await db.fetchrow("SELECT * FROM reports WHERE id=$1", rid)
    if not r:
        raise HTTPException(404, "no such report")
    return _report_meta(r) | {"markdown": reports.scoped_markdown(dict(r), user)}


@app.get("/api/reports/{rid}/download")
async def report_download(rid: int, format: str = Query("md", pattern="^(md|html|pdf)$"), user=Depends(require("reports.read"))):
    """Download a report as Markdown, HTML or PDF (audited)."""
    r = await db.fetchrow("SELECT * FROM reports WHERE id=$1", rid)
    if not r:
        raise HTTPException(404, "no such report")
    text = reports.scoped_markdown(dict(r), user)
    name = f"civic-report-{r['period']}-{r['window_to'].date()}"
    title = f"Civic Sentinel {r['period']} report {r['window_to'].date()}"
    await db.audit(user["username"], "report.download", str(rid), {"format": format})
    if format == "md":
        return Response(text, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}.md"'})
    if format == "html":
        return Response(reports.render_html(text, title), media_type="text/html; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}.html"'})
    pdf = await asyncio.to_thread(reports.render_pdf, text, title)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


class GenReport(BaseModel):
    period: str = "weekly"
    date_from: str | None = None
    date_to: str | None = None
    data: str = "live"


@app.post("/api/reports/generate")
async def gen_report(body: GenReport, user=Depends(require("reports.generate"))):
    """Generate a report now for a standard period or a custom date range."""
    custom = bool(body.date_from or body.date_to)
    if not custom and body.period not in reports.PERIOD_DAYS:
        raise HTTPException(422, "period must be daily, weekly or monthly, or give date_from and date_to")
    w = scope.parse_window(None, body.date_from, body.date_to) if custom else None
    with using(Scope(data=body.data if body.data in DATA_SCOPES else "live")):
        out = await reports.generate_report("custom" if custom else body.period, w, actor=user["username"])
    await db.audit(user["username"], "report.generate", str(out["id"]), {"period": out["period"], "data": body.data})
    return out


# --- exports ------------------------------------------------------------------------------------------------------
def _csv_cell(v) -> object:
    """Spreadsheet formula injection guard: public text must never execute when an export is opened in Excel."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return v


def _csv_response(name: str, cols: list[str], rows: list[dict]) -> StreamingResponse:
    buf = io.StringIO()
    buf.write("﻿")  # so Excel reads Gujarati and Devanagari correctly
    w = csv.writer(buf)
    w.writerow(cols)
    for row in rows:
        w.writerow([_csv_cell(row.get(c)) for c in cols])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export/records.csv")
async def export_csv(
    q: str | None = None,
    category: str | None = None,
    sentiment: str | None = None,
    intent: str | None = None,
    language: str | None = None,
    source: str | None = None,
    area: str | None = None,
    review_status: str | None = None,
    relevant: bool | None = None,
    days: float | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    issue_type: str | None = None,
    content_type: str | None = None,
    data: str = "live",
    user=Depends(require("export")),
):
    """Records with the PRD 9.1 fields, same filters as the explorer, within the role's scope (audited with row count and filters)."""
    w = _window(days, date_from, date_to) if (days or date_from or date_to) else None
    where, args = _filters(
        user,
        q=q,
        category=category,
        sentiment=sentiment,
        intent=intent,
        language=language,
        source=source,
        area=area,
        review_status=review_status,
        relevant=relevant,
        w=w,
        issue_type=issue_type,
        content_type=content_type,
        data=data,
    )
    rows = await db.fetch(f"{REC_SQL} {where} ORDER BY r.published_at DESC NULLS LAST LIMIT 20000", *args)
    await db.audit(
        user["username"],
        "export.records",
        None,
        {
            "rows": len(rows),
            "filters": {"q": q, "category": category, "sentiment": sentiment, "language": language, "source": source, "days": days, "date_from": date_from, "date_to": date_to, "data": data},
        },
    )
    out = []
    for r in rows:
        d = _rec(r)
        e = d["effective"]
        out.append(
            d
            | {
                "record_id": d["id"],
                "language": e["language"],
                "primary_category": e["primary_category"],
                "issue_type": e["issue_type"],
                "sentiment": e["sentiment"],
                "intent": e["intent"],
                "location_method": e["location_method"],
                "issue_categories": ";".join(c.get("category", "") for c in (d.get("categories") or [])),
                "location_entity": ";".join(x.get("name", "") for x in (d.get("locations") or []) if x.get("entity_id")),
                "model_version": json.dumps(d.get("model_versions") or {}),
                "evidence_reference": d.get("source_url"),
            }
        )
    cols = [
        "record_id",
        "source_id",
        "source_record_id",
        "source_url",
        "published_at",
        "ingested_at",
        "content_text",
        "language",
        "language_p",
        "issue_categories",
        "primary_category",
        "issue_type",
        "sentiment",
        "sentiment_p",
        "intent",
        "intent_p",
        "content_type",
        "severity",
        "confidence",
        "location_entity",
        "location_method",
        "review_status",
        "flags",
        "model_version",
        "evidence_reference",
        "retention_expiry",
        "synthetic",
    ]
    return _csv_response("civic_records.csv", cols, out)


@app.get("/api/export/alerts.csv")
async def export_alerts(status: str = "all", user=Depends(require("export"))):
    """Alerts as CSV, within the role's scope (audited)."""
    with using(scope_for(user)):
        rows = await analytics.list_alerts(status, limit=500)
    await db.audit(user["username"], "export.alerts", None, {"rows": len(rows), "status": status})
    return _csv_response(
        "civic_alerts.csv",
        [
            "id",
            "kind",
            "severity",
            "status",
            "title",
            "condition",
            "window_from",
            "window_to",
            "category",
            "area",
            "department",
            "confidence",
            "flags",
            "occurrences",
            "evidence_ids",
            "metrics",
            "first_triggered_at",
            "last_triggered_at",
        ],
        rows,
    )


@app.get("/api/export/departments.csv")
async def export_departments(days: float | None = None, date_from: str | None = None, date_to: str | None = None, data: str = "live", user=Depends(require("export"))):
    """Department table as CSV for a window, within the role's scope (audited)."""
    only = user.get("department") if user["role"] == "department_user" else None
    if user["role"] == "department_user" and not only:
        rows = []
    else:
        with using(scope_for(user, data)):
            rows = await analytics.departments(_window(days, date_from, date_to), with_summary=False, with_text=False, only=only)
    await db.audit(user["username"], "export.departments", None, {"rows": len(rows)})
    flat = [
        d | {"top_issues": "; ".join(f"{(i['issue_type'] or 'unspecified')} ({i['count']})" for i in d["top_issues"]), "areas": "; ".join(f"{a['name']} ({a['count']})" for a in d["areas"])}
        for d in rows
    ]
    return _csv_response(
        "civic_departments.csv", ["department", "count", "prev_count", "delta_pct", "negative_share", "prev_negative_share", "needs_review", "unclear_sentiment", "top_issues", "areas"], flat
    )


@app.get("/api/export/emerging.csv")
async def export_emerging(status: str = "all", user=Depends(require("export"))):
    """Emerging topics as CSV, within the role's scope (audited)."""
    with using(scope_for(user)):
        rows = await emerging.list_topics(status, 200)
    await db.audit(user["username"], "export.emerging", None, {"rows": len(rows)})
    return _csv_response(
        "civic_emerging.csv",
        ["id", "kind", "status", "title", "what_is_new", "score", "n", "observed", "expected", "categories", "areas", "languages", "evidence_ids", "first_seen", "window_hours", "baseline_days"],
        rows,
    )


@app.get("/api/export/corrections.csv")
async def export_corrections(user=Depends(require("review"))):
    """Reviewer decisions next to the model's labels: the raw material for evaluation and future model improvement (audited)."""
    rows = await db.fetch(
        """SELECT v.record_id, v.reviewer, v.review_status, v.changes, v.note, v.created_at, a.primary_category AS model_category, a.sentiment AS model_sentiment, a.intent AS model_intent, a.language AS model_language, r.content_text
           FROM reviews v JOIN records r ON r.id=v.record_id LEFT JOIN analyses a ON a.record_id=v.record_id ORDER BY v.created_at DESC LIMIT 20000"""
    )
    await db.audit(user["username"], "export.corrections", None, {"rows": len(rows)})
    return _csv_response(
        "civic_corrections.csv",
        ["record_id", "reviewer", "review_status", "changes", "note", "created_at", "model_category", "model_sentiment", "model_intent", "model_language", "content_text"],
        [dict(r) | {"created_at": r["created_at"].isoformat()} for r in rows],
    )


# --- sources --------------------------------------------------------------------------------------------------------
@app.get("/api/sources")
async def sources(user=Depends(require("dashboards"))):
    """Sources and their health. Configuration and error detail are for administrators."""
    rows = await db.fetch(
        """SELECT s.*, (SELECT count(*) FROM source_runs x WHERE x.source_id=s.id AND x.status IN ('error','cooldown') AND x.started_at > now() - interval '24 hours') AS errors_24h,
           (SELECT count(*) FROM records r WHERE r.source_id=s.id AND r.deleted_at IS NULL) AS records FROM sources s ORDER BY id"""
    )
    full = _can(user, "admin")
    out = []
    for r in rows:
        d = {
            "id": r["id"],
            "name": r["name"],
            "kind": r["kind"],
            "enabled": r["enabled"],
            "last_run": r["last_run"].isoformat() if r["last_run"] else None,
            "last_status": r["last_status"],
            "last_count": r["last_count"],
            "records": r["records"],
            "errors_24h": r["errors_24h"],
            "note": r["note"],
        }
        if full:
            d |= {"last_error": r["last_error"], "config": r["config"], "managed": any(s["id"] == r["id"] for s in ingest.DEFAULT_SOURCES)}
        out.append(d)
    return out


class NewSource(BaseModel):
    id: str = Field(max_length=41)
    name: str = Field(max_length=200)
    kind: str = "news"
    config: dict
    note: str = Field("", max_length=500)


USER_CONNECTORS = {"rss", "gnews", "bing-news", "mastodon", "telegram", "bluesky", "import"}


async def _check_source_config(cfg: dict) -> None:
    kind = cfg.get("type")
    if kind not in USER_CONNECTORS:
        raise HTTPException(422, f"config.type must be one of {sorted(USER_CONNECTORS)}")
    for pattern in [cfg.get("must_match")] + [f.get("must_match") for f in cfg.get("feeds") or []]:
        if pattern:
            if len(pattern) > 300:
                raise HTTPException(422, "must_match is too long")
            try:
                re.compile(pattern)
            except re.error as e:
                raise HTTPException(422, f"must_match is not a valid pattern: {e}") from e
    if kind == "rss":
        feeds = cfg.get("feeds") or []
        if not feeds or len(feeds) > 50:
            raise HTTPException(422, "an RSS source needs between 1 and 50 feeds")
        for f in feeds:
            if not await ingest.is_public_url(str(f.get("url") or "")):
                raise HTTPException(422, f"feed URL refused (must be a public http or https address): {str(f.get('url'))[:100]}")
    if "retention_days" in cfg and not (isinstance(cfg["retention_days"], int) and 1 <= cfg["retention_days"] <= 3650):
        raise HTTPException(422, "retention_days must be between 1 and 3650")


@app.post("/api/sources")
async def new_source(body: NewSource, user=Depends(require("admin"))):
    """Add a source without code: any RSS/Atom feed list, news query set, Mastodon tags or Telegram channels."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,40}", body.id):
        raise HTTPException(422, "id: lowercase letters, digits and dashes")
    if body.kind not in ("news", "social", "video", "forum"):
        raise HTTPException(422, "kind must be news, social, video or forum")
    if body.id in {s["id"] for s in ingest.DEFAULT_SOURCES}:
        raise HTTPException(409, "system-managed source; use PUT to enable or disable it")
    await _check_source_config(body.config)
    await ingest.add_source(body.id, body.name, body.kind, body.config, body.note)
    await db.audit(user["username"], "source.create", body.id, {"type": body.config.get("type")})
    return {"ok": True}


class SourceUpdate(BaseModel):
    enabled: bool | None = None
    config: dict | None = None
    name: str | None = Field(None, max_length=200)
    retention_days: int | None = Field(None, ge=1, le=3650)


@app.put("/api/sources/{sid}")
async def put_source(sid: str, body: SourceUpdate, user=Depends(require("admin"))):
    """Enable, disable, rename or reconfigure a source, or set its own retention period (which re-stamps its records' expiry)."""
    row = await db.fetchrow("SELECT config FROM sources WHERE id=$1", sid)
    if not row:
        raise HTTPException(404, "unknown source")
    managed = sid in {s["id"] for s in ingest.DEFAULT_SOURCES}
    if body.enabled is not None:
        await db.execute("UPDATE sources SET enabled=$2 WHERE id=$1", sid, body.enabled)
    if body.config is not None:
        if managed:
            raise HTTPException(409, "the connector settings of a system-managed source follow the code; add a new source instead")
        await _check_source_config(body.config)
        await db.execute("UPDATE sources SET config=$2 WHERE id=$1", sid, body.config)
    if body.name is not None and not managed:
        await db.execute("UPDATE sources SET name=$2 WHERE id=$1", sid, body.name)
    if body.retention_days is not None:
        cfg = dict(await db.fetchval("SELECT config FROM sources WHERE id=$1", sid) or {}) | {"retention_days": body.retention_days}
        await db.execute("UPDATE sources SET config=$2 WHERE id=$1", sid, cfg)
        await db.execute("UPDATE records SET retention_expiry = ingested_at + ($2 || ' days')::interval WHERE source_id=$1 AND deleted_at IS NULL", sid, str(body.retention_days))
    await db.audit(user["username"], "source.update", sid, body.model_dump(exclude_none=True))
    return {"ok": True}


@app.get("/api/sources/{sid}/runs")
async def source_runs(sid: str, limit: int = Query(20, le=100), user=Depends(require("admin"))):
    """Recent runs of a source with the outcome of each feed, and the back-off state of each feed."""
    runs = await db.fetch("SELECT id, started_at, finished_at, status, fetched, inserted, duplicates, error, detail FROM source_runs WHERE source_id=$1 ORDER BY id DESC LIMIT $2", sid, limit)
    feeds = await db.fetch("SELECT url, last_ok, last_status, last_error, consecutive_failures, next_allowed_at FROM source_feed_state WHERE source_id=$1 ORDER BY url", sid)
    return {
        "runs": [dict(r) | {"started_at": r["started_at"].isoformat(), "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None} for r in runs],
        "feeds": [dict(f) | {"last_ok": f["last_ok"].isoformat() if f["last_ok"] else None, "next_allowed_at": f["next_allowed_at"].isoformat() if f["next_allowed_at"] else None} for f in feeds],
    }


@app.post("/api/sources/{sid}/run")
async def run_source(sid: str, user=Depends(require("admin"))):
    """Run one connector now and queue what it brought in for analysis."""
    out = await ingest.run_source(sid)
    await db.audit(user["username"], "source.run", sid, {k: out.get(k) for k in ("fetched", "inserted", "duplicates", "status")})
    _spawn(job_analyze())
    return out


@app.post("/api/sources/csv/upload")
async def upload(file: UploadFile = File(...), user=Depends(require("admin"))):
    """Upload an approved CSV or JSONL dataset. A location or ward column becomes source metadata for geographic attribution."""
    raw = await file.read(config.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(raw) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"file larger than {config.MAX_UPLOAD_MB} MB")
    name = file.filename or "upload.csv"
    if not name.lower().endswith((".csv", ".jsonl")):
        raise HTTPException(422, "upload a .csv or .jsonl file")
    try:
        items, skipped = ingest.parse_upload(name, raw)
    except csv.Error as e:
        raise HTTPException(422, f"could not read the file: {e}") from e
    if not items:
        raise HTTPException(422, "no rows with text found; expected a text, content or complaint column")
    run_id = await db.fetchval("INSERT INTO source_runs(source_id) VALUES ('csv-import') RETURNING id")
    try:
        ins, dup = await ingest.insert_items("csv-import", items)
    except Exception as e:
        await db.execute("UPDATE source_runs SET finished_at=now(), status='error', fetched=$2, error=$3 WHERE id=$1", run_id, len(items), f"{type(e).__name__}"[:200])
        await db.audit(user["username"], "source.upload_failed", name, {"error": type(e).__name__})
        raise
    await db.execute(
        "UPDATE source_runs SET finished_at=now(), status='ok', fetched=$2, inserted=$3, duplicates=$4, detail=$5 WHERE id=$1", run_id, len(items), ins, dup, {"file": name, "skipped": skipped}
    )
    await db.execute("UPDATE sources SET last_run=now(), last_status='ok', last_count=$1, last_error=NULL WHERE id='csv-import'", ins)
    await db.audit(user["username"], "source.upload", name, {"inserted": ins, "duplicates": dup, "skipped": skipped})
    _spawn(job_analyze())
    return {"ingested": ins, "duplicates": dup, "skipped": skipped}


# --- administration -----------------------------------------------------------------------------------------------
@app.get("/api/admin/users")
async def users(user=Depends(require("admin"))):
    """Accounts, roles, departments and last sign-in."""
    rows = await db.fetch("SELECT username, role, department, created_at, disabled, last_login, must_change_password, locked_until FROM users ORDER BY username")
    return [dict(r) | {k: (r[k].isoformat() if r[k] else None) for k in ("created_at", "last_login", "locked_until")} for r in rows]


class NewUser(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=500)
    role: str
    department: str | None = None


def _check_role(role: str, department: str | None) -> None:
    if role not in config.ROLES:
        raise HTTPException(422, "unknown role")
    if role == "department_user" and department not in taxonomy.departments():
        raise HTTPException(422, "a department user needs a department from the configured list")


@app.post("/api/admin/users")
async def new_user(body: NewUser, user=Depends(require("admin"))):
    """Create an account. The person must choose their own password at first sign-in."""
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{2,80}", body.username):
        raise HTTPException(422, "username: letters, digits and . _ @ - only")
    _check_role(body.role, body.department)
    if problem := auth.password_problem(body.password, body.username):
        raise HTTPException(422, problem)
    if await db.fetchval("SELECT 1 FROM users WHERE username=$1", body.username):
        raise HTTPException(409, "that username exists; edit it instead")
    await db.execute(
        "INSERT INTO users(username,password_hash,role,department,must_change_password) VALUES ($1,$2,$3,$4,TRUE)", body.username, hash_password(body.password), body.role, body.department
    )
    await db.audit(user["username"], "user.create", body.username, {"role": body.role, "department": body.department})
    return {"ok": True}


class UserUpdate(BaseModel):
    role: str | None = None
    department: str | None = None
    disabled: bool | None = None
    password: str | None = Field(None, max_length=500)


@app.put("/api/admin/users/{username}")
async def update_user(username: str, body: UserUpdate, user=Depends(require("admin"))):
    """Change a role or department, disable an account, or reset a password. The last active administrator cannot be removed."""
    row = await db.fetchrow("SELECT role, department, disabled FROM users WHERE username=$1", username)
    if not row:
        raise HTTPException(404, "no such user")
    role = body.role or row["role"]
    department = body.department if body.department is not None else row["department"]
    _check_role(role, department)
    losing_admin = row["role"] == "admin" and not row["disabled"] and (role != "admin" or body.disabled is True)
    if losing_admin and await db.fetchval("SELECT count(*) FROM users WHERE role='admin' AND NOT disabled") <= 1:
        raise HTTPException(409, "this is the last active administrator")
    if body.password and (problem := auth.password_problem(body.password, username)):
        raise HTTPException(422, problem)
    await db.execute("UPDATE users SET role=$2, department=$3, disabled=COALESCE($4, disabled) WHERE username=$1", username, role, department if role == "department_user" else None, body.disabled)
    if body.password:
        await db.execute(
            "UPDATE users SET password_hash=$2, must_change_password=TRUE, password_changed_at=now(), failed_logins=0, locked_until=NULL WHERE username=$1", username, hash_password(body.password)
        )
    if body.disabled is False:
        await db.execute("UPDATE users SET failed_logins=0, locked_until=NULL WHERE username=$1", username)
    await db.audit(
        user["username"],
        "user.update",
        username,
        {
            "old": {"role": row["role"], "department": row["department"], "disabled": row["disabled"]},
            "new": {"role": role, "department": department, "disabled": body.disabled, "password_reset": bool(body.password)},
        },
    )
    return {"ok": True}


@app.get("/api/admin/audit")
async def audit(limit: int = Query(200, le=2000), actor: str | None = None, action: str | None = None, since: str | None = None, user=Depends(require("audit.read"))):
    """The audit log, newest first, filterable by actor, action and date."""
    since_ts = dt.datetime.fromisoformat(since) if since else None
    if since_ts and not since_ts.tzinfo:
        since_ts = since_ts.replace(tzinfo=dt.timezone.utc)
    rows = await db.fetch(
        "SELECT id, ts, actor, action, target, detail FROM audit_log WHERE ($1::text IS NULL OR actor=$1) AND ($2::text IS NULL OR action ILIKE '%' || $2 || '%') AND ($3::timestamptz IS NULL OR ts >= $3) ORDER BY id DESC LIMIT $4",
        actor or None,
        action or None,
        since_ts,
        limit,
    )
    return [dict(r) | {"ts": r["ts"].isoformat()} for r in rows]


@app.get("/api/admin/audit.csv")
async def audit_csv(actor: str | None = None, action: str | None = None, user=Depends(require("audit.read"))):
    """The audit log as CSV (itself audited)."""
    rows = await db.fetch(
        "SELECT id, ts, actor, action, target, detail, entry_hash FROM audit_log WHERE ($1::text IS NULL OR actor=$1) AND ($2::text IS NULL OR action ILIKE '%' || $2 || '%') ORDER BY id DESC LIMIT 100000",
        actor or None,
        action or None,
    )
    await db.audit(user["username"], "export.audit", None, {"rows": len(rows)})
    return _csv_response("civic_audit.csv", ["id", "ts", "actor", "action", "target", "detail", "entry_hash"], [dict(r) | {"ts": r["ts"].isoformat()} for r in rows])


@app.get("/api/admin/audit/verify")
async def audit_verify(user=Depends(require("audit.read"))):
    """Walks the audit log's hash chain and reports the first entry that was altered or removed, if any."""
    return await db.audit_verify()


@app.get("/api/admin/retention")
async def retention(user=Depends(require("admin"))):
    """The default retention period, per-source overrides and purge history."""
    per_source = {r["id"]: (r["config"] or {}).get("retention_days") for r in await db.fetch("SELECT id, config FROM sources WHERE config ? 'retention_days'")}
    return {
        "days": int(await db.setting("retention_days", config.RETENTION_DAYS_DEFAULT)),
        "per_source": per_source,
        "last_purge": await db.setting("last_purge"),
        "purged": await db.fetchval("SELECT count(*) FROM records WHERE deleted_at IS NOT NULL"),
        "next_expiry": (lambda v: v.isoformat() if v else None)(await db.fetchval("SELECT min(retention_expiry) FROM records WHERE deleted_at IS NULL")),
    }


class Retention(BaseModel):
    days: int = Field(ge=1, le=3650)


@app.put("/api/admin/retention")
async def put_retention(body: Retention, user=Depends(require("admin"))):
    """Set the default retention period. Records of sources with their own period keep it."""
    await db.set_setting("retention_days", body.days)
    await db.execute(
        "UPDATE records r SET retention_expiry = r.ingested_at + ($1 || ' days')::interval FROM sources s WHERE s.id=r.source_id AND r.deleted_at IS NULL AND NOT s.config ? 'retention_days'",
        str(body.days),
    )
    await db.audit(user["username"], "retention.set", None, {"days": body.days})
    return {"ok": True}


class Deletion(BaseModel):
    kind: str
    reference: str = Field(max_length=2000)
    reason: str = Field(max_length=1000)
    confirm: str | None = None


@app.get("/api/admin/deletions")
async def deletions(user=Depends(require("admin"))):
    """The register of data-subject, source-terms and retention deletions."""
    return [dict(r) | {"created_at": r["created_at"].isoformat()} for r in await db.fetch("SELECT * FROM deletion_requests ORDER BY id DESC LIMIT 200")]


@app.post("/api/admin/deletions")
async def delete_records(body: Deletion, user=Depends(require("admin"))):
    """Erase records by id, by source URL, or a whole source (repeat the source id in `confirm`). Hashes alone remain, so erased items cannot return."""
    if not body.reason.strip():
        raise HTTPException(422, "a reason is required for the register")
    reference = body.reference[:200]
    if body.kind == "record":
        if not body.reference.isdigit():
            raise HTTPException(422, "reference must be a record id")
        ids = [int(body.reference)]
    elif body.kind == "url":
        ids = [r["id"] for r in await db.fetch("SELECT id FROM records WHERE source_url=$1", body.reference)]
        reference = "url-hash:" + hashlib.sha256(body.reference.encode()).hexdigest()[:16]  # a link can name a person, so the register keeps only its hash
    elif body.kind == "source":
        if body.confirm != body.reference:
            raise HTTPException(422, "repeat the source id in `confirm` to erase every record of a source")
        ids = [r["id"] for r in await db.fetch("SELECT id FROM records WHERE source_id=$1", body.reference)]
    else:
        raise HTTPException(422, "kind must be record, url or source")
    n = await ingest.erase_records(ids, kind=body.kind, reference=reference, reason=body.reason, actor=user["username"])
    return {"erased": n}


class AnalyticsScope(BaseModel):
    include_synthetic: bool


@app.put("/api/admin/analytics-scope")
async def put_analytics_scope(body: AnalyticsScope, user=Depends(require("admin"))):
    """Whether background alerts, topics and summaries include the demo set. Off by default; meant for demonstrations only."""
    await db.set_setting("analytics_include_synthetic", body.include_synthetic)
    await db.audit(user["username"], "analytics_scope.set", None, {"include_synthetic": body.include_synthetic})
    return {"ok": True}


@app.get("/api/admin/settings")
async def admin_settings(user=Depends(require("admin"))):
    """Current operating settings the Administration page shows."""
    return {
        "include_synthetic": bool(await db.setting("analytics_include_synthetic", False)),
        "env": config.ENV,
        "demo_users": config.DEMO_USERS,
        "scheduler": config.SCHEDULER,
        "timezone": config.TIMEZONE,
        "ingest_every_min": config.INGEST_EVERY_MIN,
        "analyze_every_min": config.ANALYZE_EVERY_MIN,
        "trends_every_min": config.TRENDS_EVERY_MIN,
        "summary_every_min": config.SUMMARY_EVERY_MIN,
        "report_daily_hour": config.REPORT_DAILY_HOUR,
        "smtp_configured": bool(config.SMTP_HOST),
    }


@app.put("/api/admin/taxonomy")
async def put_taxonomy(doc: dict, user=Depends(require("admin"))):
    """Replace categories, issue types and the category-to-department mapping. New labels mark existing analyses stale for re-analysis."""
    old_hash = taxonomy.label_hash()
    clean = await taxonomy.save(doc)
    await db.audit(
        user["username"],
        "taxonomy.update",
        None,
        {"categories": list(clean["categories"]), "departments": {k: v for k, v in clean["departments"].items()}, "label_space_changed": taxonomy.label_hash() != old_hash},
    )
    return taxonomy.document()


@app.delete("/api/admin/taxonomy")
async def reset_taxonomy(user=Depends(require("admin"))):
    """Return to the shipped taxonomy."""
    await taxonomy.reset()
    await db.audit(user["username"], "taxonomy.reset")
    return taxonomy.document()


@app.post("/api/admin/wards")
async def upload_wards(file: UploadFile = File(...), source: str = "uploaded GeoJSON", user=Depends(require("admin"))):
    """Upload the official ward boundaries as GeoJSON: maps gain polygons and each locality its ward."""
    raw = await file.read(config.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        raise HTTPException(422, f"not valid JSON: {e}") from e
    try:
        out = await geoutil.load_wards(doc, source[:200])
    except (KeyError, TypeError, IndexError) as e:
        raise HTTPException(422, f"unexpected GeoJSON structure: {e}") from e
    await db.audit(user["username"], "wards.upload", source[:200], out)
    return out


@app.get("/api/admin/notifications")
async def get_notifications(user=Depends(require("alerts.configure"))):
    """Webhook and email delivery settings, and recent deliveries."""
    recent = await db.fetch(
        "SELECT n.id, n.alert_id, n.channel, n.target, n.status, n.error, n.created_at, a.title FROM notifications n LEFT JOIN alerts a ON a.id=n.alert_id ORDER BY n.id DESC LIMIT 20"
    )
    return await notify.settings_doc() | {"smtp_configured": bool(config.SMTP_HOST), "recent": [dict(r) | {"created_at": r["created_at"].isoformat()} for r in recent]}


@app.put("/api/admin/notifications")
async def put_notifications(doc: dict, user=Depends(require("alerts.configure"))):
    """Configure delivery: a webhook and/or addresses, minimum severity and alert kinds."""
    clean = notify.validate(doc)
    if clean["webhook_url"] and not await ingest.is_public_url(clean["webhook_url"]):
        raise HTTPException(422, "the webhook must be a public http(s) address; set CIVIC_ALLOW_PRIVATE_FEEDS=1 for one on RMC's own network")
    await db.set_setting("notifications", clean)
    await db.audit(user["username"], "notifications.update", None, {k: v for k, v in clean.items() if k != "webhook_url"} | {"webhook": bool(clean["webhook_url"])})
    return clean


@app.post("/api/admin/notifications/test")
async def test_notifications(user=Depends(require("alerts.configure"))):
    """Send a test message through the configured channels."""
    out = await notify.send_test()
    await db.audit(user["username"], "notifications.test", None, out)
    return out


@app.get("/api/admin/backups")
async def backups(user=Depends(require("admin"))):
    """Backups on disk and the results of the last backup and restore drill."""
    return {"files": ops.list_backups(), "last_backup": await db.setting("last_backup"), "last_restore_drill": await db.setting("last_restore_drill"), "keep": config.BACKUP_KEEP}


@app.post("/api/admin/backups/run")
async def backup_now(user=Depends(require("admin"))):
    """Take a backup now."""
    out = await ops.run_backup()
    await db.audit(user["username"], "backup.run", out.get("file"), {"ok": out.get("ok")})
    return out


@app.post("/api/admin/backups/drill")
async def backup_drill(user=Depends(require("admin"))):
    """Restore the latest backup into a throw-away database, compare row counts and drop it. The live database is not touched."""
    out = await ops.restore_drill()
    await db.audit(user["username"], "backup.restore_drill", out.get("backup"), {"ok": out.get("ok"), "mismatches": out.get("mismatches")})
    return out


@app.get("/api/admin/kpis")
async def kpis(user=Depends(require("kpis.read"))):
    """The PRD section 14 indicators computed from live data: alert precision, traceability, freshness, correction rate, adoption, reliability."""
    return await metrics.kpis()


@app.get("/api/admin/latency")
async def latency(user=Depends(require("kpis.read"))):
    """Recent p50 and p95 latency per route."""
    return metrics.latency_summary()


@app.get("/api/metrics")
async def prometheus(request: Request):
    """Prometheus metrics, for an administrator's session or the bearer in CIVIC_METRICS_TOKEN."""
    bearer = request.headers.get("authorization", "")[7:]
    if not (config.METRICS_TOKEN and bearer == config.METRICS_TOKEN):
        user = await current_user(request)
        if not _can(user, "admin"):
            raise HTTPException(403, "administrators only")
    return PlainTextResponse(await metrics.prometheus(), media_type="text/plain; version=0.0.4")


@app.get("/api/eval")
async def evaluation(user=Depends(require("evaluation.read"))):
    """The latest evaluation: per-language and per-content-type results, gates, confusion matrices and reviewer agreement."""
    r = await db.fetchrow("SELECT data, generated_at FROM evaluations ORDER BY id DESC LIMIT 1")
    return (r["data"] | {"generated_at": r["generated_at"].isoformat()}) if r else {"available": False}


class Reanalyze(BaseModel):
    scope: str = "stale"
    limit: int = Field(500, ge=1, le=5000)


@app.post("/api/admin/reanalyze")
async def reanalyze(body: Reanalyze, user=Depends(require("admin"))):
    """Re-label records in the background: stale, rules, all, synthetic or a source id. Reviewer decisions are kept."""
    _spawn(job_reanalyze(body.scope, body.limit))
    await db.audit(user["username"], "reanalyze", body.scope, {"limit": body.limit})
    return {"started": True, "scope": body.scope}


class Pipeline(BaseModel):
    steps: list[str] = ["ingest", "analyze", "alerts", "emerging", "summaries"]


@app.post("/api/pipeline/run")
async def pipeline(body: Pipeline, user=Depends(require("admin"))):
    """Run selected pipeline steps now, in order, in the background."""

    async def run() -> None:
        if "ingest" in body.steps:
            await job_ingest()
        if "analyze" in body.steps:
            await job_analyze()
        if {"trends", "alerts", "emerging"} & set(body.steps):
            await job_trends()
        if "summaries" in body.steps:
            await job_summaries()

    _spawn(run())
    await db.audit(user["username"], "pipeline.run", None, {"steps": body.steps})
    return {"started": True}


# --- annotation -----------------------------------------------------------------------------------------------------
class NewSet(BaseModel):
    name: str = Field(max_length=49)
    size: int = 500
    description: str = Field("", max_length=500)
    source: str | None = None


@app.get("/api/annotation/sets")
async def annotation_sets(user=Depends(require("annotate"))):
    """Labelling sets and how far each has got."""
    return await annotation.overview()


@app.post("/api/annotation/sets")
async def create_annotation_set(body: NewSet, user=Depends(require("annotate"))):
    """Draw a stratified sample of real records to label blind; the set becomes part of the evaluation."""
    out = await annotation.create_set(body.name, body.size, description=body.description, created_by=user["username"], source=body.source)
    await db.audit(user["username"], "annotation.set_create", body.name, out)
    return out


@app.get("/api/annotation/sets/{name}/next")
async def annotation_next(name: str, user=Depends(require("annotate"))):
    """The next record for this annotator: text and provenance only, never a model answer."""
    return {"task": await annotation.next_task(name, user["username"])}


class Annotation(BaseModel):
    labels: dict


@app.post("/api/annotation/sets/{name}/{record_id}")
async def annotation_submit(name: str, record_id: int, body: Annotation, user=Depends(require("annotate"))):
    """Store one annotator's labels for one record."""
    try:
        await annotation.submit(name, record_id, user["username"], body.labels)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    await db.audit(user["username"], "annotation.submit", f"{name}/{record_id}")
    return {"ok": True}


@app.get("/api/annotation/sets/{name}/report")
async def annotation_report(name: str, user=Depends(require("annotate"))):
    """Progress, chance-corrected agreement between annotators, and the model scored against this set."""
    return await annotation.report(name)


# --- static ---------------------------------------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(config.WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")
