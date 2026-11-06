"""Trends, anomaly detection, alerts, grounded department summaries and reports.

Counting rules (PRD FR-06 safeguards): only relevant records count; near-duplicate clusters count ONCE; records a
reviewer marked irrelevant/excluded are out; reviewer corrections override model labels; a minimum sample applies
before any alert; every alert carries its observed/baseline numbers and the record ids behind it.
"""
from __future__ import annotations
import asyncio, datetime as dt, json, logging, math, re
from typing import Any
from . import config, db
from .models_client import generator, Unavailable

log = logging.getLogger("civic.analytics")

EFF = """
eff AS (
  SELECT r.id, r.source_id, r.published_at, r.ingested_at, r.synthetic, r.content_text, COALESCE(a.dedupe_cluster, r.id) AS cluster, a.is_duplicate,
         a.language, a.location_method, a.severity, rs.review_status,
         (COALESCE(a.relevant,false) OR rs.review_status IN ('relevant','corrected')) AND COALESCE(rs.review_status,'pending') NOT IN ('irrelevant','excluded') AS relevant,
         COALESCE(rs.corrected->>'primary_category', a.primary_category) AS category,
         COALESCE(rs.corrected->>'sentiment', a.sentiment) AS sentiment,
         COALESCE(rs.corrected->>'intent', a.intent) AS intent
  FROM records r JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id
  WHERE r.deleted_at IS NULL)
"""

def dept_of(category: str | None) -> str | None:
    for d, cats in config.DEPARTMENTS.items():
        if category in cats: return d
    return None

def window(days: int, end: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime]:
    end = end or dt.datetime.now(dt.timezone.utc)
    return end - dt.timedelta(days=days), end

async def overview(days: int = 7) -> dict:
    f, t = window(days); pf, _ = window(days, f)
    tot = await db.fetchrow(f"""WITH {EFF} SELECT count(*) AS analyzed, count(*) FILTER (WHERE relevant) AS relevant,
        count(*) FILTER (WHERE review_status='needs_verification') AS needs_review, count(*) FILTER (WHERE synthetic) AS synthetic,
        count(*) FILTER (WHERE relevant AND location_method<>'unknown') AS located FROM eff WHERE published_at BETWEEN $1 AND $2""", f, t)
    records = await db.fetchval("SELECT count(*) FROM records WHERE deleted_at IS NULL AND published_at BETWEEN $1 AND $2", f, t)
    def counts(col):
        return db.fetch(f"WITH {EFF} SELECT {col} AS k, count(DISTINCT cluster) AS n FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2 GROUP BY 1", f, t)
    sent, intent, lang = await asyncio.gather(counts("sentiment"), counts("intent"), counts("language"))
    cats = await db.fetch(f"""WITH {EFF} SELECT category, count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg
                              FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2 GROUP BY 1 ORDER BY 2 DESC""", f, t)
    series = await db.fetch(f"""WITH {EFF} SELECT date_trunc('day', published_at)::date AS d, count(DISTINCT cluster) AS total,
                                count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS negative, count(DISTINCT cluster) FILTER (WHERE intent='complaint') AS complaints
                                FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2 GROUP BY 1 ORDER BY 1""", f, t)
    cur = await db.fetch(f"WITH {EFF} SELECT category, count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2 GROUP BY 1", f, t)
    prev = await db.fetch(f"WITH {EFF} SELECT category, count(DISTINCT cluster) AS n FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2 GROUP BY 1", pf, f)
    pc = {r["category"]: r["n"] for r in prev}; depts: dict[str, dict] = {}
    for r in cur:
        d = dept_of(r["category"]) or "Unmapped"
        x = depts.setdefault(d, {"department": d, "count": 0, "prev_count": 0, "neg": 0})
        x["count"] += r["n"]; x["neg"] += r["neg"]; x["prev_count"] += pc.get(r["category"], 0)
    for x in depts.values():
        x["delta_pct"] = round(100 * (x["count"] - x["prev_count"]) / x["prev_count"], 1) if x["prev_count"] else None
        x["negative_share"] = round(x["neg"] / x["count"], 3) if x["count"] else 0
    alerts = await db.fetch("SELECT id, title, severity, category, area, metrics, created_at FROM alerts WHERE status='open' ORDER BY created_at DESC LIMIT 10")
    return {"window": {"from": f.isoformat(), "to": t.isoformat(), "days": days},
            "totals": {"records": records, "analyzed": tot["analyzed"], "relevant": tot["relevant"], "needs_review": tot["needs_review"], "synthetic": tot["synthetic"], "located": tot["located"]},
            "sentiment": {r["k"]: r["n"] for r in sent if r["k"]}, "intent": {r["k"]: r["n"] for r in intent if r["k"]},
            "categories": [{"category": r["category"], "count": r["n"], "negative_share": round(r["neg"] / r["n"], 3) if r["n"] else 0} for r in cats if r["category"]],
            "languages": {r["k"]: r["n"] for r in lang if r["k"]},
            "departments": sorted(depts.values(), key=lambda x: -x["count"]),
            "series": [{"date": r["d"].isoformat(), "total": r["total"], "negative": r["negative"], "complaints": r["complaints"]} for r in series],
            "emerging": [{"id": a["id"], "title": a["title"], "severity": a["severity"], "category": a["category"], "area": a["area"],
                          "zscore": (a["metrics"] or {}).get("zscore"), "n": (a["metrics"] or {}).get("n"), "created_at": a["created_at"].isoformat()} for a in alerts],
            "data_note": "Counts are near-duplicate clusters of relevant records in the window; reviewer corrections override model labels. Online feedback is not a representative poll."}

async def geo(days: int = 7, category: str | None = None) -> dict:
    f, t = window(days)
    rows = await db.fetch(f"""WITH {EFF} SELECT g.id AS entity_id, g.name, g.name_gu, g.kind, g.lat, g.lon, g.approx,
            count(DISTINCT e.cluster) AS n, count(DISTINCT e.cluster) FILTER (WHERE e.sentiment='negative') AS neg,
            count(DISTINCT e.cluster) FILTER (WHERE rl.method='explicit') AS explicit, count(DISTINCT e.cluster) FILTER (WHERE rl.method<>'explicit') AS inferred,
            jsonb_agg(DISTINCT e.category) AS cats
            FROM eff e JOIN record_locations rl ON rl.record_id=e.id JOIN gazetteer g ON g.id=rl.entity_id
            WHERE e.relevant AND e.published_at BETWEEN $1 AND $2 AND ($3::text IS NULL OR e.category=$3) AND g.kind<>'city' GROUP BY g.id ORDER BY n DESC""", f, t, category)
    areas = []
    for r in rows:
        tc = await db.fetch(f"WITH {EFF} SELECT category, count(DISTINCT cluster) AS n FROM eff e JOIN record_locations rl ON rl.record_id=e.id WHERE rl.entity_id=$3 AND e.relevant AND e.published_at BETWEEN $1 AND $2 GROUP BY 1 ORDER BY 2 DESC LIMIT 3", f, t, r["entity_id"])
        areas.append({"entity_id": r["entity_id"], "name": r["name"], "name_gu": r["name_gu"], "kind": r["kind"], "lat": r["lat"], "lon": r["lon"], "approx": r["approx"],
                      "count": r["n"], "negative": r["neg"], "explicit": r["explicit"], "inferred": r["inferred"], "top_categories": [{"category": x["category"], "count": x["n"]} for x in tc]})
    cov = await db.fetchrow(f"WITH {EFF} SELECT count(DISTINCT cluster) FILTER (WHERE location_method<>'unknown') AS located, count(DISTINCT cluster) FILTER (WHERE location_method='unknown') AS unlocated FROM eff WHERE relevant AND published_at BETWEEN $1 AND $2", f, t)
    total = (cov["located"] or 0) + (cov["unlocated"] or 0)
    return {"areas": areas, "coverage": {"located": cov["located"], "unlocated": cov["unlocated"], "pct": round(100 * (cov["located"] or 0) / total, 1) if total else 0},
            "note": "Points are approximate locality centroids from the gazetteer, never post coordinates. Ward boundaries await the official RMC shapefile."}

# --- trends & alerts ------------------------------------------------------------------------------------------
DEFAULT_RULES = [
    {"id": "volume_spike", "kind": "volume_spike", "params": {"window_hours": 24, "baseline_days": 28, "z_min": 2.0, "n_min": 5}, "description": "Category (and category x area) volume in the last window vs the mean/sd of the same-length windows over the baseline period."},
    {"id": "negative_share", "kind": "negative_share", "params": {"window_days": 7, "z_min": 2.0, "n_min": 10}, "description": "Negative-sentiment share this window vs the previous window (two-proportion z)."},
    {"id": "locality_repeat", "kind": "locality_repeat", "params": {"window_days": 7, "min_clusters": 3}, "description": "Repeated, independent reports of the same category in the same area."},
    {"id": "source_failure", "kind": "source_failure", "params": {"max_age_min": 90}, "description": "A connector failed or has not run within the expected interval."},
]

async def ensure_rules() -> None:
    for r in DEFAULT_RULES:
        await db.execute("INSERT INTO alert_rules(id,kind,params,description) VALUES ($1,$2,$3,$4) ON CONFLICT (id) DO NOTHING", r["id"], r["kind"], r["params"], r["description"])

async def _counts_by_window(hours: int, n_windows: int, category: str | None, entity: str | None) -> list[int]:
    now = dt.datetime.now(dt.timezone.utc); out = []
    join = "JOIN record_locations rl ON rl.record_id=e.id AND rl.entity_id=$4" if entity else ""
    for i in range(n_windows):
        t = now - dt.timedelta(hours=hours * i); f = t - dt.timedelta(hours=hours)
        n = await db.fetchval(f"WITH {EFF} SELECT count(DISTINCT e.cluster) FROM eff e {join} WHERE e.relevant AND e.published_at > $1 AND e.published_at <= $2 AND ($3::text IS NULL OR e.category=$3) AND $4::text IS NOT DISTINCT FROM $4::text", f, t, category, entity)
        out.append(int(n or 0))
    return out

async def _evidence(category: str | None, entity: str | None, since: dt.datetime, limit: int = 12) -> list[int]:
    join = "JOIN record_locations rl ON rl.record_id=e.id AND rl.entity_id=$3" if entity else ""
    rows = await db.fetch(f"WITH {EFF} SELECT DISTINCT ON (e.cluster) e.id FROM eff e {join} WHERE e.relevant AND e.published_at > $1 AND ($2::text IS NULL OR e.category=$2) AND $3::text IS NOT DISTINCT FROM $3::text ORDER BY e.cluster, e.severity DESC NULLS LAST LIMIT $4", since, category, entity, limit)
    return [r["id"] for r in rows]

async def _upsert_alert(kind: str, severity: str, title: str, condition: str, wf, wt, category, area, metrics: dict, confidence: float, evidence: list[int]) -> None:
    fp = f"{kind}|{category}|{area}|{wt.date().isoformat()}"
    await db.execute("""INSERT INTO alerts(kind,severity,title,condition,window_from,window_to,category,area,department,metrics,confidence,evidence_ids,fingerprint)
                        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13) ON CONFLICT (fingerprint) DO UPDATE SET metrics=EXCLUDED.metrics, evidence_ids=EXCLUDED.evidence_ids, confidence=EXCLUDED.confidence, updated_at=now()""",
                     kind, severity, title, condition, wf, wt, category, area, dept_of(category), metrics, confidence, evidence, fp)

async def run_alerts() -> dict:
    await ensure_rules()
    rules = {r["id"]: dict(r) for r in await db.fetch("SELECT * FROM alert_rules WHERE enabled")}
    now = dt.datetime.now(dt.timezone.utc); made = 0
    gaz = {r["id"]: r["name"] for r in await db.fetch("SELECT id, name FROM gazetteer")}
    cats = [c for c in config.CATEGORIES if c != "not_civic"]
    if "volume_spike" in rules:
        p = rules["volume_spike"]["params"]; H = int(p.get("window_hours", 24)); NW = max(3, int(p.get("baseline_days", 28)) * 24 // H)
        areas = [None] + [r["entity_id"] for r in await db.fetch("SELECT entity_id, count(*) FROM record_locations GROUP BY 1 ORDER BY 2 DESC LIMIT 25")]
        for cat in cats:
            for ent in areas:
                series = await _counts_by_window(H, NW + 1, cat, ent)
                obs, base = series[0], series[1:]
                if obs < int(p.get("n_min", 5)) or len(base) < 3: continue
                mean = sum(base) / len(base); sd = math.sqrt(sum((b - mean) ** 2 for b in base) / max(1, len(base) - 1))
                z = (obs - mean) / max(sd, math.sqrt(max(mean, 1.0)))
                if z >= float(p.get("z_min", 2.0)):
                    ev = await _evidence(cat, ent, now - dt.timedelta(hours=H)); area = gaz.get(ent) if ent else None
                    sev = "high" if z >= 4 else "medium"; conf = round(min(0.95, 0.5 + 0.1 * z), 2)
                    await _upsert_alert("volume_spike", sev, f"Unusual volume: {cat.replace('_',' ')}" + (f" in {area}" if area else ""),
                                        f"{obs} independent reports in the last {H} h vs baseline mean {mean:.1f} (sd {sd:.1f}) over {len(base)} windows; z={z:.1f}",
                                        now - dt.timedelta(hours=H), now, cat, area, {"observed": obs, "baseline": round(mean, 2), "sd": round(sd, 2), "zscore": round(z, 2), "n": obs, "windows": len(base)}, conf, ev); made += 1
    if "negative_share" in rules:
        p = rules["negative_share"]["params"]; D = int(p.get("window_days", 7)); f, t = window(D); pf, _ = window(D, f)
        for cat in cats:
            a = await db.fetchrow(f"WITH {EFF} SELECT count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg FROM eff WHERE relevant AND category=$3 AND published_at BETWEEN $1 AND $2", f, t, cat)
            b = await db.fetchrow(f"WITH {EFF} SELECT count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg FROM eff WHERE relevant AND category=$3 AND published_at BETWEEN $1 AND $2", pf, f, cat)
            n1, k1, n2, k2 = a["n"], a["neg"], b["n"], b["neg"]
            if min(n1, n2) < int(p.get("n_min", 10)): continue
            p1, p2 = k1 / n1, k2 / n2; pp = (k1 + k2) / (n1 + n2); se = math.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2)) or 1e-9; z = (p1 - p2) / se
            if z >= float(p.get("z_min", 2.0)):
                ev = await _evidence(cat, None, f)
                await _upsert_alert("negative_share", "medium" if z < 3.5 else "high", f"Negative sentiment rising: {cat.replace('_',' ')}",
                                    f"negative share {p1:.0%} (n={n1}) vs {p2:.0%} (n={n2}) in the previous {D} days; z={z:.1f}", f, t, cat, None,
                                    {"observed": round(p1, 3), "baseline": round(p2, 3), "zscore": round(z, 2), "n": n1, "negative_share": round(p1, 3)}, round(min(0.95, 0.5 + 0.1 * z), 2), ev); made += 1
    if "locality_repeat" in rules:
        p = rules["locality_repeat"]["params"]; D = int(p.get("window_days", 7)); f, t = window(D)
        rows = await db.fetch(f"""WITH {EFF} SELECT e.category, rl.entity_id, count(DISTINCT e.cluster) AS n FROM eff e JOIN record_locations rl ON rl.record_id=e.id
                                  WHERE e.relevant AND e.published_at BETWEEN $1 AND $2 AND e.category<>'not_civic' GROUP BY 1,2 HAVING count(DISTINCT e.cluster) >= $3""", f, t, int(p.get("min_clusters", 3)))
        for r in rows:
            ev = await _evidence(r["category"], r["entity_id"], f); area = gaz.get(r["entity_id"], r["entity_id"])
            await _upsert_alert("locality_repeat", "low" if r["n"] < 6 else "medium", f"Repeated reports: {r['category'].replace('_',' ')} at {area}",
                                f"{r['n']} independent reports in {D} days about the same service in the same area", f, t, r["category"], area, {"observed": r["n"], "n": r["n"], "baseline": int(p.get("min_clusters", 3))}, 0.6, ev); made += 1
    if "source_failure" in rules:
        p = rules["source_failure"]["params"]
        for s in await db.fetch("SELECT * FROM sources WHERE enabled AND id NOT IN ('csv-import','synthetic-demo')"):
            stale = s["last_run"] is None or (now - s["last_run"]).total_seconds() > 60 * int(p.get("max_age_min", 90))
            if s["last_status"] == "error" or stale:
                await _upsert_alert("source_failure", "low", f"Source not healthy: {s['name']}", f"last status {s['last_status']}, last run {s['last_run']}; analytics coverage may be reduced",
                                    now - dt.timedelta(hours=24), now, None, s["id"], {"last_error": (s["last_error"] or "")[:200], "n": 0}, 0.9, []); made += 1
    return {"alerts_evaluated": made}

# --- grounded department summaries -------------------------------------------------------------------------
SUM_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "summary": {"type": "string", "maxLength": 1200},
    "priorities": {"type": "array", "maxItems": 4, "items": {"type": "object", "additionalProperties": False, "properties": {
        "title": {"type": "string", "maxLength": 90}, "reason": {"type": "string", "maxLength": 240},
        "evidence_ids": {"type": "array", "maxItems": 6, "items": {"type": "integer"}}}, "required": ["title", "reason", "evidence_ids"]}},
    "conflicts_or_uncertainty": {"type": "string", "maxLength": 400}}, "required": ["summary", "priorities", "conflicts_or_uncertainty"]}
SUM_SYS = ("You write for a municipal department head. Use ONLY the evidence records given; every factual sentence must cite record ids "
           "as [rec:ID]. Do not invent locations, dates or numbers. State clearly when the evidence is thin or conflicting. Plain English, "
           "no hype, at most 150 words in the summary. Priorities are areas to INVESTIGATE, not conclusions that a service failed.")
CITE_RE = re.compile(r"\[rec:(\d+)\]")

async def department_summary(dept: str, days: int = 7, *, min_n: int = 5) -> dict:
    cats = config.DEPARTMENTS.get(dept, []); f, t = window(days)
    rows = await db.fetch(f"""WITH {EFF} SELECT DISTINCT ON (e.cluster) e.id, e.content_text, e.published_at, e.sentiment, e.intent, e.severity, a.summary_en, a.locations
                              FROM eff e JOIN analyses a ON a.record_id=e.id WHERE e.relevant AND e.category = ANY($3) AND e.published_at BETWEEN $1 AND $2
                              ORDER BY e.cluster, e.severity DESC NULLS LAST""", f, t, cats)
    rows = sorted(rows, key=lambda r: (-(r["severity"] or 0), r["published_at"] or t))[:25]
    if len(rows) < min_n:
        text = f"Insufficient evidence: only {len(rows)} independent relevant record(s) for {dept} in the last {days} days (minimum {min_n}). No summary generated."
        rid = await db.fetchval("INSERT INTO summaries(department,days,text,citations,insufficient,model,priorities) VALUES ($1,$2,$3,'[]',true,'rule',$4) RETURNING id", dept, days, text, [])
        return {"text": text, "citations": [], "insufficient": True, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "model": "rule", "priorities": [], "id": rid}
    ev = "\n".join(f"[rec:{r['id']}] {r['published_at'].date() if r['published_at'] else '?'} | {r['sentiment']}/{r['intent']} | sev {r['severity']:.0f} | "
                   f"areas: {', '.join(l.get('name','?') for l in (r['locations'] or []) if l.get('entity_id')) or 'unknown'} | {(r['summary_en'] or r['content_text'])[:260]}" for r in rows)
    user = f"DEPARTMENT: {dept}\nWINDOW: last {days} days ({len(rows)} independent records; duplicates already collapsed)\nEVIDENCE:\n{ev}"
    try:
        out = await generator.json(SUM_SYS, user, SUM_SCHEMA, name="dept_summary", max_tokens=700, temperature=0.2)
    except Unavailable as e:
        return {"text": f"Summary unavailable: generator offline ({e}).", "citations": [], "insufficient": False, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "model": None, "priorities": []}
    valid = {r["id"] for r in rows}
    text = out.get("summary", ""); cited = [int(x) for x in CITE_RE.findall(text) if int(x) in valid]
    bad = {int(x) for x in CITE_RE.findall(text)} - valid
    if bad: text = CITE_RE.sub(lambda m: m.group(0) if int(m.group(1)) in valid else "[unverified citation removed]", text)
    unc = out.get("conflicts_or_uncertainty")
    if unc: text += f"\n\nUncertainty: {unc}"
    pri = [{"title": p["title"], "reason": p["reason"], "evidence_ids": [i for i in p.get("evidence_ids", []) if i in valid]} for p in out.get("priorities", [])]
    model = generator.model
    rid = await db.fetchval("INSERT INTO summaries(department,days,text,citations,insufficient,model,priorities) VALUES ($1,$2,$3,$4,false,$5,$6) RETURNING id", dept, days, text, cited, model, pri)
    return {"text": text, "citations": cited, "insufficient": False, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "model": model, "priorities": pri, "id": rid,
            "grounding": {"cited": len(cited), "removed": len(bad), "evidence_n": len(rows)}}

async def departments(days: int = 7, *, with_summary: bool = True) -> list[dict]:
    f, t = window(days); pf, _ = window(days, f); out = []
    for dept, cats in config.DEPARTMENTS.items():
        cur = await db.fetchrow(f"WITH {EFF} SELECT count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg FROM eff WHERE relevant AND category=ANY($3) AND published_at BETWEEN $1 AND $2", f, t, cats)
        prev = await db.fetchrow(f"WITH {EFF} SELECT count(DISTINCT cluster) AS n, count(DISTINCT cluster) FILTER (WHERE sentiment='negative') AS neg FROM eff WHERE relevant AND category=ANY($3) AND published_at BETWEEN $1 AND $2", pf, f, cats)
        top = await db.fetch(f"WITH {EFF} SELECT category, count(DISTINCT cluster) AS n FROM eff WHERE relevant AND category=ANY($3) AND published_at BETWEEN $1 AND $2 GROUP BY 1 ORDER BY 2 DESC", f, t, cats)
        areas = await db.fetch(f"WITH {EFF} SELECT g.name, count(DISTINCT e.cluster) AS n FROM eff e JOIN record_locations rl ON rl.record_id=e.id JOIN gazetteer g ON g.id=rl.entity_id WHERE e.relevant AND e.category=ANY($3) AND e.published_at BETWEEN $1 AND $2 AND g.kind<>'city' GROUP BY 1 ORDER BY 2 DESC LIMIT 6", f, t, cats)
        rep = await db.fetch(f"WITH {EFF} SELECT DISTINCT ON (cluster) id, content_text, sentiment, published_at, severity FROM eff WHERE relevant AND category=ANY($3) AND published_at BETWEEN $1 AND $2 ORDER BY cluster, severity DESC NULLS LAST LIMIT 40", f, t, cats)
        rep = sorted(rep, key=lambda r: -(r["severity"] or 0))[:5]
        s = await db.fetchrow("SELECT * FROM summaries WHERE department=$1 AND days=$2 ORDER BY generated_at DESC LIMIT 1", dept, days) if with_summary else None
        n, pn = cur["n"], prev["n"]
        out.append({"department": dept, "categories": cats, "count": n, "prev_count": pn, "delta_pct": round(100 * (n - pn) / pn, 1) if pn else None,
                    "negative_share": round(cur["neg"] / n, 3) if n else 0, "prev_negative_share": round(prev["neg"] / pn, 3) if pn else 0,
                    "top_issues": [{"category": r["category"], "count": r["n"]} for r in top], "areas": [{"name": r["name"], "count": r["n"]} for r in areas],
                    "representative": [{"id": r["id"], "content_text": r["content_text"][:300], "sentiment": r["sentiment"], "published_at": r["published_at"].isoformat() if r["published_at"] else None} for r in rep],
                    "summary": ({"text": s["text"], "citations": s["citations"], "insufficient": s["insufficient"], "generated_at": s["generated_at"].isoformat(), "model": s["model"]} if s else None),
                    "priorities": (s["priorities"] if s else [])})
    return out

async def refresh_summaries(days: int = 7) -> int:
    n = 0
    for dept in config.DEPARTMENTS:
        await department_summary(dept, days); n += 1
    return n

# --- reports ----------------------------------------------------------------------------------------------
PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}

async def generate_report(period: str = "weekly") -> dict:
    days = PERIOD_DAYS.get(period, 7); ov = await overview(days); deps = await departments(days); g = await geo(days)
    alerts = await db.fetch("SELECT * FROM alerts WHERE created_at > now() - ($1 || ' days')::interval ORDER BY severity DESC, created_at DESC LIMIT 25", str(days))
    stats = {"window": ov["window"], "totals": ov["totals"], "sentiment": ov["sentiment"], "intent": ov["intent"], "languages": ov["languages"],
             "top_categories": ov["categories"][:6], "departments": [{k: d[k] for k in ("department", "count", "prev_count", "delta_pct", "negative_share")} for d in deps],
             "alerts": [{"title": a["title"], "severity": a["severity"], "condition": a["condition"]} for a in alerts[:8]], "coverage": g["coverage"]}
    try:
        exec_sum = await generator.text("You write a 90-120 word executive summary for municipal administrators from the JSON statistics given. Use only the numbers present; "
                                        "name the window; say that online feedback is not a representative poll; no recommendations beyond 'investigate'. Plain prose, no markdown.",
                                        json.dumps(stats, default=str), max_tokens=300)
    except Unavailable:
        exec_sum = "Executive summary unavailable (generator offline); the tables below are complete."
    f, t = ov["window"]["from"][:10], ov["window"]["to"][:10]
    md = [f"# Civic Sentinel {period} report - {f} to {t}", "", f"*Generated {dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes')} UTC. "
          f"Window {days} day(s). Denominator: {ov['totals']['relevant']} relevant records ({ov['totals']['analyzed']} analysed, {ov['totals']['synthetic']} synthetic demo records included).*", "",
          "## Executive summary", "", exec_sum.strip(), "", "## Sentiment and intent", "",
          "| Sentiment | Clusters |", "|---|---|", *[f"| {k} | {v} |" for k, v in ov["sentiment"].items()], "",
          "| Intent | Clusters |", "|---|---|", *[f"| {k} | {v} |" for k, v in ov["intent"].items()], "",
          "## Department-wise breakdown", "", "| Department | This window | Previous | Change | Negative share |", "|---|---|---|---|---|",
          *[f"| {d['department']} | {d['count']} | {d['prev_count']} | {d['delta_pct'] if d['delta_pct'] is not None else 'n/a'}% | {d['negative_share']:.0%} |" for d in deps], "",
          "## Emerging and recurring concerns", ""]
    md += [f"- **{a['severity'].upper()}** {a['title']}: {a['condition']} (evidence: {', '.join('rec:' + str(i) for i in (a['evidence_ids'] or [])[:6]) or 'none'})" for a in alerts] or ["- No alerts in the window."]
    md += ["", "## Geographic findings", "", f"Location coverage: {g['coverage']['located']} located / {g['coverage']['unlocated']} unlocated ({g['coverage']['pct']}%). {g['note']}", ""]
    md += [f"- {a['name']} ({a['kind']}): {a['count']} reports, {a['negative']} negative, explicit {a['explicit']} / inferred {a['inferred']}" for a in g["areas"][:10]] or ["- No located reports."]
    md += ["", "## Department summaries (evidence-linked)", ""]
    for d in deps:
        s = d["summary"]
        md += [f"### {d['department']}", "", (s["text"] if s else "No summary generated yet."), ""]
        for p in d["priorities"]: md.append(f"- Investigate: **{p['title']}** - {p['reason']} ({', '.join('rec:' + str(i) for i in p['evidence_ids'])})")
        md.append("")
    md += ["## Data coverage and limitations", "", f"- Languages: {ov['languages']}", "- Sources: public Reddit listings, Google News RSS, Bluesky and Mastodon public timelines, approved CSV imports, and a labelled synthetic demo set. X, Instagram, Facebook and YouTube comments are not collected (access not procured).",
           "- Near-duplicate clusters count once; records marked irrelevant/excluded by reviewers are excluded; reviewer corrections override model labels.",
           "- Points are gazetteer centroids (approximate). Ward attribution requires the official RMC ward map.", "- This is observable online feedback, not a representative poll of Rajkot residents."]
    data = {"stats": stats, "departments": deps, "geo": g, "alerts": [dict(a) | {"created_at": a["created_at"].isoformat(), "updated_at": a["updated_at"].isoformat(), "window_from": str(a["window_from"]), "window_to": str(a["window_to"])} for a in alerts]}
    rid = await db.fetchval("INSERT INTO reports(period,window_from,window_to,markdown,data) VALUES ($1,$2,$3,$4,$5) RETURNING id", period, dt.datetime.fromisoformat(ov["window"]["from"]), dt.datetime.fromisoformat(ov["window"]["to"]), "\n".join(md), json.loads(json.dumps(data, default=str)))
    return {"id": rid, "period": period, "markdown": "\n".join(md)}
