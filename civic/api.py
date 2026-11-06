"""FastAPI application: role-based API, audit log, dashboard static page, background scheduler."""
from __future__ import annotations
import asyncio, csv, datetime as dt, io, json, logging
from contextlib import asynccontextmanager
from typing import Any
from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from . import analytics, config, db, emerging, ingest, nlp
from .auth import current_user, require, make_token, verify_password, hash_password, ensure_demo_users, ROLE_RANK
from .models_client import decider, generator, embedder

log = logging.getLogger("civic.api")
scheduler = AsyncIOScheduler()
_jobs_running: set[str] = set()

async def _guarded(name: str, coro_fn, *a, **kw):
    if name in _jobs_running: return {"skipped": f"{name} already running"}
    _jobs_running.add(name)
    try: return await coro_fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        log.exception("job %s failed", name); return {"error": str(e)[:200]}
    finally: _jobs_running.discard(name)

async def job_ingest(): return await _guarded("ingest", ingest.run_all)
async def job_analyze(): return await _guarded("analyze", nlp.analyze_pending, 300)
async def job_trends():
    out = await _guarded("alerts", analytics.run_alerts)
    em = await _guarded("emerging", emerging.compute_emerging)
    return {"alerts": out, "emerging": em}
async def _reanalyze_all(scope: str, limit: int) -> int:
    if scope == "rules": return await nlp.reapply_rules(limit)
    total = 0; last = 0
    while total < limit:
        d, last = await nlp.reanalyze(scope, min(100, limit - total), last); total += d
        if d == 0: break
    return total
async def job_reanalyze(scope: str = "stale", limit: int = 500): return await _guarded("reanalyze", _reanalyze_all, scope, limit)
async def job_summaries(): return await _guarded("summaries", analytics.refresh_summaries, 7)
async def job_retention(): return await _guarded("retention", ingest.purge_expired)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_schema(); await ingest.ensure_sources(); await analytics.ensure_rules(); await ensure_demo_users(); await ingest.load_gazetteer()
    if config.env("CIVIC_SCHEDULER", "1") == "1":
        scheduler.add_job(job_ingest, "interval", minutes=config.INGEST_EVERY_MIN, id="ingest")
        scheduler.add_job(job_analyze, "interval", minutes=config.ANALYZE_EVERY_MIN, id="analyze")
        scheduler.add_job(job_trends, "interval", minutes=config.TRENDS_EVERY_MIN, id="trends")
        scheduler.add_job(job_summaries, "interval", minutes=config.SUMMARY_EVERY_MIN, id="summaries")
        scheduler.add_job(job_retention, "interval", hours=6, id="retention")
        scheduler.start()
    yield
    if scheduler.running: scheduler.shutdown(wait=False)
    await db.close()

app = FastAPI(title="Civic Sentinel", version="0.1.0", lifespan=lifespan)

@app.middleware("http")
async def audit_mw(request: Request, call_next):
    resp = await call_next(request)
    if request.method in ("POST", "PUT", "DELETE") and request.url.path.startswith("/api/") and request.url.path != "/api/auth/login":
        actor = getattr(request.state, "user", None)
        await db.audit(actor, f"{request.method} {request.url.path}", None, {"status": resp.status_code, "ip": request.client.host if request.client else None})
    return resp

class Login(BaseModel): username: str; password: str
@app.post("/api/auth/login")
async def login(body: Login):
    u = await db.fetchrow("SELECT * FROM users WHERE username=$1", body.username)
    if not u or u["disabled"] or not verify_password(body.password, u["password_hash"]):
        await db.audit(body.username, "login.failed"); raise HTTPException(401, "invalid credentials")
    await db.audit(body.username, "login.ok")
    return {"token": make_token(u["username"], u["role"], u["department"]), "user": {"username": u["username"], "role": u["role"], "department": u["department"]}}

@app.get("/api/health")
async def health():
    d, g, e = await asyncio.gather(decider.health(), generator.health(), embedder.health())
    last = await db.fetchval("SELECT max(last_run) FROM sources"); pend = await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL")
    stale = await db.fetchval("SELECT count(*) FROM analyses WHERE model_versions->>'prompt' IS DISTINCT FROM $1", nlp.PROMPT_VERSION)
    return {"status": "ok", "db": True, "models": {"decider": d, "generator": g, "embeddings": e}, "prompt_version": nlp.PROMPT_VERSION, "stale_analyses": stale,
            "last_ingest": last.isoformat() if last else None, "pending_analysis": pend, "jobs_running": sorted(_jobs_running)}

@app.get("/api/overview")
async def overview(days: int = 7, user=Depends(current_user)): return await analytics.overview(days)

def _rec(r) -> dict:
    d = dict(r)
    for k in ("published_at", "ingested_at", "analyzed_at"):
        if d.get(k): d[k] = d[k].isoformat()
    d.pop("embedding", None); d.pop("raw", None); d.pop("content_hash", None); d.pop("lang_hint", None); d.pop("author_ref", None)
    return d

REC_SQL = """SELECT r.id, r.source_id, r.source_record_id, r.source_url, r.published_at, r.ingested_at, r.content_text, r.synthetic,
  a.language, a.language_p, a.script, a.romanized, a.relevant, a.relevance_p, a.primary_category, a.categories, a.intent, a.intent_p, a.sentiment, a.sentiment_p,
  a.sentiment_target, a.severity, a.summary_en, a.key_phrases, a.locations, a.location_method, a.is_duplicate, a.dedupe_cluster, a.model_versions, a.analyzed_at,
  COALESCE(rs.review_status,'pending') AS review_status, rs.corrected
  FROM records r LEFT JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id WHERE r.deleted_at IS NULL"""

def _filters(q, category, sentiment, intent, language, source, area, review_status, relevant, days, user) -> tuple[str, list]:
    w, args = [], []
    def add(cond, val): args.append(val); w.append(cond.replace("?", f"${len(args)}"))
    if q: add("r.content_text ILIKE '%' || ? || '%'", q)
    if category: add("(COALESCE(rs.corrected->>'primary_category', a.primary_category)=? OR a.categories @> jsonb_build_array(jsonb_build_object('category', ?::text)))", category); args.append(category); w[-1] = w[-1].replace("?", f"${len(args)}")
    if sentiment: add("COALESCE(rs.corrected->>'sentiment', a.sentiment)=?", sentiment)
    if intent: add("COALESCE(rs.corrected->>'intent', a.intent)=?", intent)
    if language: add("a.language=?", language)
    if source: add("r.source_id=?", source)
    if area: add("EXISTS (SELECT 1 FROM record_locations rl JOIN gazetteer g ON g.id=rl.entity_id WHERE rl.record_id=r.id AND (g.id=? OR g.name ILIKE ?))", area); args.append(area); w[-1] = w[-1].replace("?", f"${len(args)}")
    if review_status: add("COALESCE(rs.review_status,'pending')=?", review_status)
    if relevant is not None: add("COALESCE(a.relevant,false)=?", relevant)
    if days: add("r.published_at > now() - (? || ' days')::interval", str(days))
    if user["role"] == "department_user" and user.get("department"):
        cats = config.DEPARTMENTS.get(user["department"], [])
        add("COALESCE(rs.corrected->>'primary_category', a.primary_category) = ANY(?)", cats)
    return (" AND " + " AND ".join(w)) if w else "", args

@app.get("/api/records")
async def records(q: str | None = None, category: str | None = None, sentiment: str | None = None, intent: str | None = None, language: str | None = None,
                  source: str | None = None, area: str | None = None, review_status: str | None = None, relevant: bool | None = None, days: int | None = None,
                  page: int = 1, size: int = Query(50, le=500), user=Depends(current_user)):
    where, args = _filters(q, category, sentiment, intent, language, source, area, review_status, relevant, days, user)
    total = await db.fetchval(f"SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id WHERE r.deleted_at IS NULL {where}", *args)
    rows = await db.fetch(f"{REC_SQL} {where} ORDER BY r.published_at DESC NULLS LAST, r.id DESC LIMIT {int(size)} OFFSET {int((page-1)*size)}", *args)
    return {"items": [_rec(r) for r in rows], "total": total, "page": page, "size": size}

@app.get("/api/records/{rid}")
async def record(rid: int, user=Depends(current_user)):
    r = await db.fetchrow(f"{REC_SQL} AND r.id=$1", rid)
    if not r: raise HTTPException(404)
    d = _rec(r)
    revs = await db.fetch("SELECT id, reviewer, review_status, changes, note, created_at FROM reviews WHERE record_id=$1 ORDER BY created_at DESC", rid)
    d["reviews"] = [dict(x) | {"created_at": x["created_at"].isoformat()} for x in revs]
    sim = await db.fetch("""SELECT b.record_id AS id, r.content_text, 1 - (b.embedding <=> a.embedding) AS score FROM analyses a JOIN analyses b ON b.record_id<>a.record_id
                            JOIN records r ON r.id=b.record_id WHERE a.record_id=$1 AND a.embedding IS NOT NULL AND b.embedding IS NOT NULL AND r.deleted_at IS NULL ORDER BY b.embedding <=> a.embedding LIMIT 5""", rid)
    d["similar"] = [{"id": s["id"], "content_text": s["content_text"][:200], "score": round(float(s["score"]), 3)} for s in sim]
    raw = await db.fetchval("SELECT raw FROM analyses WHERE record_id=$1", rid)
    if ROLE_RANK[user["role"]] >= ROLE_RANK["analyst"]: d["model_answers"] = raw
    await db.audit(user["username"], "record.view", str(rid))
    return d

class Review(BaseModel):
    review_status: str; primary_category: str | None = None; sentiment: str | None = None; intent: str | None = None
    location_confirmed: bool | None = None; note: str = ""
@app.post("/api/records/{rid}/review")
async def review(rid: int, body: Review, user=Depends(require("analyst"))):
    if body.review_status not in ("relevant", "irrelevant", "needs_verification", "corrected", "excluded", "pending"): raise HTTPException(422, "bad status")
    changes = {k: v for k, v in body.model_dump().items() if k in ("primary_category", "sentiment", "intent", "location_confirmed") and v is not None}
    await db.execute("INSERT INTO reviews(record_id, reviewer, review_status, changes, note) VALUES ($1,$2,$3,$4,$5)", rid, user["username"], body.review_status, changes, body.note)
    await db.execute("""INSERT INTO record_review_state(record_id, review_status, corrected, updated_at) VALUES ($1,$2,$3,now())
                        ON CONFLICT (record_id) DO UPDATE SET review_status=EXCLUDED.review_status, corrected=record_review_state.corrected || EXCLUDED.corrected, updated_at=now()""", rid, body.review_status, changes)
    await db.audit(user["username"], "record.review", str(rid), {"status": body.review_status, "changes": changes})
    return {"ok": True}

@app.get("/api/geo")
async def geo(days: int = 7, category: str | None = None, user=Depends(current_user)): return await analytics.geo(days, category or None)
@app.get("/api/gazetteer")
async def gazetteer(user=Depends(current_user)): return [dict(r) for r in await db.fetch("SELECT id,name,name_gu,name_hi,kind,lat,lon,approx,ward FROM gazetteer ORDER BY kind,name")]

@app.get("/api/emerging")
async def emerging_topics(status: str = "active", limit: int = 40, user=Depends(current_user)):
    out = await emerging.list_topics(status, limit)
    if user["role"] == "department_user" and user.get("department"):
        cats = set(config.DEPARTMENTS.get(user["department"], [])); out = [t for t in out if set(t.get("categories") or []) & cats]
    return out
@app.get("/api/trends")
async def trends(days: int = Query(28, ge=7, le=120), user=Depends(current_user)): return await emerging.trends(days)

@app.get("/api/departments")
async def departments(days: int = 7, user=Depends(current_user)):
    out = await analytics.departments(days)
    if user["role"] == "department_user" and user.get("department"): out = [d for d in out if d["department"] == user["department"]]
    return out
@app.post("/api/departments/{name}/summarize")
async def summarize(name: str, days: int = 7, user=Depends(require("analyst"))):
    if name not in config.DEPARTMENTS: raise HTTPException(404)
    return await analytics.department_summary(name, days)

@app.get("/api/alerts")
async def alerts(status: str = "open", user=Depends(current_user)):
    rows = await db.fetch("SELECT * FROM alerts WHERE ($1='all' OR status=$1) ORDER BY created_at DESC LIMIT 200", status)
    return [dict(r) | {k: (r[k].isoformat() if r[k] else None) for k in ("window_from", "window_to", "created_at", "updated_at")} for r in rows]
class AlertStatus(BaseModel): status: str; note: str = ""
@app.post("/api/alerts/{aid}/status")
async def alert_status(aid: int, body: AlertStatus, user=Depends(require("analyst"))):
    if body.status not in ("open", "acknowledged", "resolved", "dismissed"): raise HTTPException(422)
    await db.execute("UPDATE alerts SET status=$2, notes=notes || $3::jsonb, updated_at=now() WHERE id=$1", aid, body.status, [{"by": user["username"], "note": body.note, "status": body.status, "at": dt.datetime.now(dt.timezone.utc).isoformat()}])
    await db.audit(user["username"], "alert.status", str(aid), {"status": body.status}); return {"ok": True}
@app.get("/api/alert-rules")
async def alert_rules(user=Depends(current_user)): return [dict(r) for r in await db.fetch("SELECT * FROM alert_rules ORDER BY id")]
class RuleUpdate(BaseModel): enabled: bool | None = None; params: dict | None = None
@app.put("/api/alert-rules/{rid}")
async def put_rule(rid: str, body: RuleUpdate, user=Depends(require("admin"))):
    if body.enabled is not None: await db.execute("UPDATE alert_rules SET enabled=$2 WHERE id=$1", rid, body.enabled)
    if body.params is not None: await db.execute("UPDATE alert_rules SET params=$2 WHERE id=$1", rid, body.params)
    await db.audit(user["username"], "alert_rule.update", rid, body.model_dump()); return {"ok": True}

@app.get("/api/reports")
async def reports(period: str | None = None, user=Depends(current_user)):
    rows = await db.fetch("SELECT id, period, window_from, window_to, generated_at FROM reports WHERE ($1::text IS NULL OR period=$1) ORDER BY generated_at DESC LIMIT 50", period)
    return [dict(r) | {k: r[k].isoformat() for k in ("window_from", "window_to", "generated_at")} for r in rows]
@app.get("/api/reports/{rid}")
async def report(rid: int, user=Depends(current_user)):
    r = await db.fetchrow("SELECT * FROM reports WHERE id=$1", rid)
    if not r: raise HTTPException(404)
    return dict(r) | {k: r[k].isoformat() for k in ("window_from", "window_to", "generated_at")}
class GenReport(BaseModel): period: str = "weekly"
@app.post("/api/reports/generate")
async def gen_report(body: GenReport, user=Depends(require("analyst"))):
    out = await analytics.generate_report(body.period); await db.audit(user["username"], "report.generate", str(out["id"]), {"period": body.period}); return out

@app.get("/api/export/records.csv")
async def export_csv(q: str | None = None, category: str | None = None, sentiment: str | None = None, intent: str | None = None, language: str | None = None,
                     source: str | None = None, area: str | None = None, review_status: str | None = None, relevant: bool | None = None, days: int | None = None, user=Depends(require("analyst"))):
    where, args = _filters(q, category, sentiment, intent, language, source, area, review_status, relevant, days, user)
    rows = await db.fetch(f"{REC_SQL} {where} ORDER BY r.published_at DESC NULLS LAST LIMIT 20000", *args)
    await db.audit(user["username"], "export.csv", None, {"rows": len(rows), "filters": {"q": q, "category": category, "days": days}})
    buf = io.StringIO(); cols = ["id", "source_id", "source_url", "published_at", "language", "relevant", "relevance_p", "primary_category", "intent", "intent_p", "sentiment", "sentiment_p", "severity", "location_method", "locations", "review_status", "synthetic", "content_text"]
    w = csv.writer(buf); w.writerow(cols)
    for r in rows:
        d = _rec(r); w.writerow([";".join(l.get("name", "") for l in (d.get("locations") or []) if l.get("entity_id")) if c == "locations" else d.get(c) for c in cols])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=civic_records.csv"})

@app.get("/api/sources")
async def sources(user=Depends(current_user)):
    rows = await db.fetch("""SELECT s.*, (SELECT count(*) FROM source_runs x WHERE x.source_id=s.id AND x.status='error' AND x.started_at > now() - interval '24 hours') AS errors_24h FROM sources s ORDER BY id""")
    return [{"id": r["id"], "name": r["name"], "kind": r["kind"], "enabled": r["enabled"], "last_run": r["last_run"].isoformat() if r["last_run"] else None, "last_status": r["last_status"], "last_count": r["last_count"], "errors_24h": r["errors_24h"], "note": r["note"], "last_error": r["last_error"]} for r in rows]
class NewSource(BaseModel): id: str; name: str; kind: str = "news"; config: dict; note: str = ""
@app.post("/api/sources")
async def new_source(body: NewSource, user=Depends(require("admin"))):
    import re as _re
    if not _re.fullmatch(r"[a-z0-9][a-z0-9-]{2,40}", body.id): raise HTTPException(422, "id: lowercase letters, digits and dashes")
    if body.config.get("type") not in set(ingest.CONNECTORS) | {"import"}: raise HTTPException(422, f"config.type must be one of {sorted(set(ingest.CONNECTORS) | {'import'})}")
    if body.id in {s["id"] for s in ingest.DEFAULT_SOURCES}: raise HTTPException(409, "system-managed source; use PUT to enable/disable")
    await ingest.add_source(body.id, body.name, body.kind, body.config, body.note)
    await db.audit(user["username"], "source.create", body.id, {"type": body.config.get("type")}); return {"ok": True}
class SourceUpdate(BaseModel): enabled: bool | None = None; config: dict | None = None; name: str | None = None
@app.put("/api/sources/{sid}")
async def put_source(sid: str, body: SourceUpdate, user=Depends(require("admin"))):
    if not await db.fetchval("SELECT 1 FROM sources WHERE id=$1", sid): raise HTTPException(404)
    if body.enabled is not None: await db.execute("UPDATE sources SET enabled=$2 WHERE id=$1", sid, body.enabled)
    if body.config is not None: await db.execute("UPDATE sources SET config=$2 WHERE id=$1", sid, body.config)
    if body.name is not None: await db.execute("UPDATE sources SET name=$2 WHERE id=$1", sid, body.name)
    await db.audit(user["username"], "source.update", sid, body.model_dump(exclude_none=True)); return {"ok": True}
@app.post("/api/sources/{sid}/run")
async def run_source(sid: str, user=Depends(require("admin"))):
    out = await ingest.run_source(sid); await db.audit(user["username"], "source.run", sid, out); asyncio.create_task(job_analyze()); return out
@app.post("/api/sources/csv/upload")
async def upload(file: UploadFile = File(...), user=Depends(require("admin"))):
    items = ingest.parse_upload(file.filename or "upload.csv", await file.read())
    ins, dup = await ingest.insert_items("csv-import", items); await db.execute("UPDATE sources SET last_run=now(), last_status='ok', last_count=$1 WHERE id='csv-import'", ins)
    await db.audit(user["username"], "source.upload", file.filename, {"inserted": ins, "duplicates": dup}); asyncio.create_task(job_analyze()); return {"ingested": ins, "duplicates": dup}

@app.get("/api/admin/users")
async def users(user=Depends(require("admin"))): return [dict(r) | {"created_at": r["created_at"].isoformat()} for r in await db.fetch("SELECT username, role, department, created_at, disabled FROM users ORDER BY username")]
class NewUser(BaseModel): username: str; password: str; role: str; department: str | None = None
@app.post("/api/admin/users")
async def new_user(body: NewUser, user=Depends(require("admin"))):
    if body.role not in config.ROLES: raise HTTPException(422, "bad role")
    await db.execute("INSERT INTO users(username,password_hash,role,department) VALUES ($1,$2,$3,$4) ON CONFLICT (username) DO UPDATE SET password_hash=EXCLUDED.password_hash, role=EXCLUDED.role, department=EXCLUDED.department", body.username, hash_password(body.password), body.role, body.department)
    await db.audit(user["username"], "user.upsert", body.username, {"role": body.role}); return {"ok": True}
@app.get("/api/admin/audit")
async def audit(limit: int = 200, user=Depends(require("municipal_admin"))): return [dict(r) | {"ts": r["ts"].isoformat()} for r in await db.fetch("SELECT * FROM audit_log ORDER BY id DESC LIMIT $1", limit)]
@app.get("/api/admin/retention")
async def retention(user=Depends(require("admin"))):
    return {"days": int(await db.setting("retention_days", config.RETENTION_DAYS_DEFAULT)), "last_purge": await db.setting("last_purge"), "purged": await db.fetchval("SELECT count(*) FROM records WHERE deleted_at IS NOT NULL")}
class Retention(BaseModel): days: int
@app.put("/api/admin/retention")
async def put_retention(body: Retention, user=Depends(require("admin"))):
    await db.set_setting("retention_days", body.days); await db.execute("UPDATE records SET retention_expiry = ingested_at + ($1 || ' days')::interval WHERE deleted_at IS NULL", str(body.days))
    await db.audit(user["username"], "retention.set", None, {"days": body.days}); return {"ok": True}

@app.get("/api/eval")
async def evaluation(user=Depends(current_user)):
    r = await db.fetchrow("SELECT data, generated_at FROM evaluations ORDER BY id DESC LIMIT 1")
    return (r["data"] | {"generated_at": r["generated_at"].isoformat()}) if r else {"available": False}
class Reanalyze(BaseModel): scope: str = "stale"; limit: int = 500
@app.post("/api/admin/reanalyze")
async def reanalyze(body: Reanalyze, user=Depends(require("admin"))):
    asyncio.create_task(job_reanalyze(body.scope, min(body.limit, 5000))); await db.audit(user["username"], "reanalyze", body.scope, {"limit": body.limit})
    return {"started": True, "scope": body.scope}
class Pipeline(BaseModel): steps: list[str] = ["ingest", "analyze", "trends", "alerts", "emerging", "summaries"]
@app.post("/api/pipeline/run")
async def pipeline(body: Pipeline, user=Depends(require("admin"))):
    async def run():
        if "ingest" in body.steps: await job_ingest()
        if "analyze" in body.steps: await job_analyze()
        if "trends" in body.steps or "alerts" in body.steps or "emerging" in body.steps: await job_trends()
        if "summaries" in body.steps: await job_summaries()
    asyncio.create_task(run()); await db.audit(user["username"], "pipeline.run", None, {"steps": body.steps}); return {"started": True}
@app.get("/api/search")
async def search(q: str, k: int = 20, user=Depends(current_user)): return {"items": await nlp.search(q, k)}

@app.get("/")
async def index(): return FileResponse(config.WEB_DIR / "index.html")
