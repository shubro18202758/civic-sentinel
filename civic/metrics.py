"""Application metrics and the PRD section 14 pilot indicators. Latency histograms are in-process; indicators are computed from the database."""

from __future__ import annotations

import logging
import time
from collections import Counter, deque

from . import analytics, config, db
from .models_client import decider, embedder, generator

log = logging.getLogger("civic.metrics")
STARTED = time.time()
_latency: dict[tuple[str, str], deque] = {}
_status: Counter = Counter()


def observe(method: str, route: str, status: int, seconds: float) -> None:
    key = (method, route)
    _latency.setdefault(key, deque(maxlen=2000)).append(seconds)
    _status[(method, route, status // 100)] += 1


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def latency_summary() -> list[dict]:
    out = []
    for (method, route), d in sorted(_latency.items()):
        v = list(d)
        out.append({"method": method, "route": route, "count": len(v), "p50_ms": round(1000 * percentile(v, 0.5), 1), "p95_ms": round(1000 * percentile(v, 0.95), 1)})
    return out


async def prometheus() -> str:
    lines = ["# HELP civic_uptime_seconds Seconds since the API process started", "# TYPE civic_uptime_seconds gauge", f"civic_uptime_seconds {time.time() - STARTED:.0f}"]
    lines += ["# HELP civic_http_requests_total Requests by route and status class", "# TYPE civic_http_requests_total counter"]
    lines += [f'civic_http_requests_total{{method="{m}",route="{r}",class="{c}xx"}} {n}' for (m, r, c), n in sorted(_status.items())]
    lines += ["# HELP civic_http_request_p95_seconds Recent p95 latency by route", "# TYPE civic_http_request_p95_seconds gauge"]
    lines += [f'civic_http_request_p95_seconds{{method="{m}",route="{r}"}} {percentile(list(d), 0.95):.4f}' for (m, r), d in sorted(_latency.items())]
    backlog = await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL")
    failed = await db.fetchval("SELECT count(*) FROM analysis_failures")
    opened = await db.fetchval("SELECT count(*) FROM alerts WHERE status='open'")
    lines += [f"civic_analysis_backlog {backlog}", f"civic_analysis_failures {failed}", f"civic_alerts_open {opened}"]
    for s in await db.fetch("SELECT id, last_status, extract(epoch from now()-last_run) AS age FROM sources WHERE enabled AND last_run IS NOT NULL"):
        lines.append(f'civic_source_age_seconds{{source="{s["id"]}",status="{s["last_status"]}"}} {float(s["age"]):.0f}')
    for name, client in (("decider", decider), ("generator", generator), ("embedder", embedder)):
        lines.append(f'civic_model_breaker_open{{model="{name}"}} {1 if client.breaker.open else 0}')
    return "\n".join(lines) + "\n"


async def freshness(days: int = 7) -> dict:
    """Publication to dashboard (where the source's timestamp is trustworthy) and ingestion to dashboard. Backfills and imports are excluded."""
    row = await db.fetchrow(
        """WITH x AS (SELECT extract(epoch FROM a.analyzed_at - r.ingested_at) AS ingest_lag, extract(epoch FROM r.ingested_at - r.published_at) AS pub_lag
                      FROM records r JOIN analyses a ON a.record_id=r.id
                      WHERE r.ingested_at > now() - ($1 || ' days')::interval AND NOT r.synthetic AND NOT (r.metadata ? 'backfill') AND a.analyzed_at - r.ingested_at < interval '6 hours')
           SELECT count(*) AS n, percentile_cont(0.5) WITHIN GROUP (ORDER BY ingest_lag) AS ingest_p50, percentile_cont(0.95) WITHIN GROUP (ORDER BY ingest_lag) AS ingest_p95,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY pub_lag + ingest_lag) FILTER (WHERE pub_lag BETWEEN 0 AND 86400) AS pub_p50,
                  percentile_cont(0.95) WITHIN GROUP (ORDER BY pub_lag + ingest_lag) FILTER (WHERE pub_lag BETWEEN 0 AND 86400) AS pub_p95,
                  count(*) FILTER (WHERE pub_lag BETWEEN 0 AND 86400) AS pub_n FROM x""",
        str(days),
    )

    def minutes(v) -> float | None:
        return round(float(v) / 60, 1) if v is not None else None

    return {
        "days": days,
        "records": row["n"],
        "ingest_to_dashboard_p50_min": minutes(row["ingest_p50"]),
        "ingest_to_dashboard_p95_min": minutes(row["ingest_p95"]),
        "fresh_records": row["pub_n"],
        "publication_to_dashboard_p50_min": minutes(row["pub_p50"]),
        "publication_to_dashboard_p95_min": minutes(row["pub_p95"]),
        "target_p95_min": 15,
    }


async def reliability(days: int = 30) -> dict:
    row = await db.fetchrow(
        """SELECT (SELECT count(*) FROM analyses a JOIN records r ON r.id=a.record_id WHERE a.analyzed_at > now() - ($1 || ' days')::interval) AS ok,
                  (SELECT count(*) FROM analysis_failures WHERE kind='processing' AND last_at > now() - ($1 || ' days')::interval) AS processing_failures,
                  (SELECT count(*) FROM analysis_failures WHERE kind='infrastructure' AND last_at > now() - ($1 || ' days')::interval) AS infrastructure_failures,
                  (SELECT count(*) FROM analysis_failures WHERE given_up) AS given_up""",
        str(days),
    )
    total = row["ok"] + row["processing_failures"]
    return {
        "days": days,
        "analysed": row["ok"],
        "processing_failures": row["processing_failures"],
        "infrastructure_failures": row["infrastructure_failures"],
        "given_up": row["given_up"],
        "success_rate": round(row["ok"] / total, 4) if total else None,
        "target": 0.99,
    }


async def availability(days: int = 30) -> dict:
    """From heartbeats written every five minutes the service is up. Counted from the first heartbeat, so it is honest about a short history."""
    row = await db.fetchrow("SELECT count(*) AS n, min(ts) AS first FROM heartbeats WHERE ts > now() - ($1 || ' days')::interval", str(days))
    if not row["n"]:
        return {"days": days, "samples": 0, "availability": None, "target": 0.99}
    span = await db.fetchval("SELECT extract(epoch FROM now() - $1::timestamptz)", row["first"])
    expected = max(1, int(float(span) / 300) + 1)
    return {"days": days, "samples": row["n"], "expected": expected, "since": row["first"].isoformat(), "availability": round(min(1.0, row["n"] / expected), 4), "target": 0.99}


async def source_health(days: int = 7) -> list[dict]:
    rows = await db.fetch(
        """SELECT s.id, s.name, s.enabled, s.last_status, count(x.*) AS runs, count(x.*) FILTER (WHERE x.status IN ('ok','partial','empty')) AS good_runs, COALESCE(sum(x.inserted),0) AS inserted
           FROM sources s LEFT JOIN source_runs x ON x.source_id=s.id AND x.started_at > now() - ($1 || ' days')::interval GROUP BY s.id ORDER BY s.id""",
        str(days),
    )
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "enabled": r["enabled"],
            "last_status": r["last_status"],
            "runs": r["runs"],
            "success_rate": round(r["good_runs"] / r["runs"], 3) if r["runs"] else None,
            "inserted": int(r["inserted"]),
        }
        for r in rows
    ]


async def alert_precision() -> dict:
    """PRD 14: actionable alerts over reviewed alerts. Acknowledged and resolved count as actionable, dismissed as not; automatic clears are not a verdict."""
    rows = await db.fetch("SELECT kind, status, count(*) AS n FROM alerts WHERE status IN ('acknowledged','resolved','dismissed') GROUP BY 1,2")
    by_kind: dict[str, dict] = {}
    for r in rows:
        x = by_kind.setdefault(r["kind"], {"actionable": 0, "dismissed": 0})
        x["dismissed" if r["status"] == "dismissed" else "actionable"] += r["n"]
    for x in by_kind.values():
        x["precision"] = round(x["actionable"] / (x["actionable"] + x["dismissed"]), 3)
    act = sum(x["actionable"] for x in by_kind.values())
    dis = sum(x["dismissed"] for x in by_kind.values())
    return {"reviewed": act + dis, "actionable": act, "precision": round(act / (act + dis), 3) if act + dis else None, "by_kind": by_kind}


async def correction_rate(days: int = 90) -> dict:
    """PRD 14: predictions changed by reviewers over predictions reviewed, overall and by category and language."""
    rows = await db.fetch(
        """SELECT DISTINCT ON (v.record_id) v.record_id, v.review_status, v.changes, a.primary_category, a.language, a.sentiment, a.intent FROM reviews v JOIN analyses a ON a.record_id=v.record_id
           WHERE v.created_at > now() - ($1 || ' days')::interval AND v.review_status NOT IN ('pending','needs_verification') ORDER BY v.record_id, v.created_at DESC""",
        str(days),
    )
    total = changed = 0
    by_cat: Counter = Counter()
    by_cat_changed: Counter = Counter()
    by_lang: Counter = Counter()
    by_lang_changed: Counter = Counter()
    for r in rows:
        ch = r["changes"] or {}
        was_changed = r["review_status"] in ("irrelevant", "excluded") or any(k in ch and ch[k] != r[k] for k in ("primary_category", "sentiment", "intent"))
        total += 1
        changed += was_changed
        by_cat[r["primary_category"]] += 1
        by_lang[r["language"]] += 1
        if was_changed:
            by_cat_changed[r["primary_category"]] += 1
            by_lang_changed[r["language"]] += 1
    return {
        "days": days,
        "reviewed": total,
        "corrected": changed,
        "rate": round(changed / total, 3) if total else None,
        "by_category": {k: {"reviewed": v, "corrected": by_cat_changed[k]} for k, v in by_cat.items()},
        "by_language": {k: {"reviewed": v, "corrected": by_lang_changed[k]} for k, v in by_lang.items()},
    }


async def geographic_precision() -> dict:
    """PRD 14: correct location assignments among those a person checked (confirmed vs rejected model assignments)."""
    row = await db.fetchrow(
        "SELECT count(*) FILTER (WHERE status='confirmed') AS confirmed, count(*) FILTER (WHERE status='rejected') AS rejected, count(*) FILTER (WHERE status='added') AS added FROM record_locations"
    )
    checked = row["confirmed"] + row["rejected"]
    return {"checked": checked, "confirmed": row["confirmed"], "rejected": row["rejected"], "missed_and_added": row["added"], "precision": round(row["confirmed"] / checked, 3) if checked else None}


async def adoption(days: int = 30) -> dict:
    rows = await db.fetch(
        """SELECT actor, action, count(*) AS n FROM audit_log WHERE ts > now() - ($1 || ' days')::interval AND actor IS NOT NULL AND actor<>'system' AND action NOT LIKE 'login.failed%'
           GROUP BY 1,2""",
        str(days),
    )
    users = {r["actor"] for r in rows}
    actions: Counter = Counter()
    for r in rows:
        actions[r["action"].split(".")[0]] += r["n"]
    logins = {r["actor"] for r in rows if r["action"] == "login.ok"}
    registered = await db.fetchval("SELECT count(*) FROM users WHERE NOT disabled")
    return {"days": days, "registered_users": registered, "active_users": len(users), "users_who_signed_in": len(logins), "actions": dict(actions.most_common(12))}


async def kpis() -> dict:
    ev = await db.fetchrow("SELECT data, generated_at FROM evaluations ORDER BY id DESC LIMIT 1")
    data = (ev["data"] if ev else {}) or {}
    o = data.get("overall") or {}
    return {
        "classification": {
            "generated_at": ev["generated_at"].isoformat() if ev else None,
            "category_macro_f1": o.get("category_macro_f1"),
            "sentiment_macro_f1": o.get("sentiment_macro_f1"),
            "intent_macro_f1": o.get("intent_macro_f1"),
            "language_accuracy": o.get("language_accuracy"),
            "real_data_test": (data.get("sets") or {}).get("rajkot-silver-test"),
        },
        "alert_precision": await alert_precision(),
        "evidence_traceability": await analytics.trace_evidence(),
        "freshness": await freshness(),
        "correction_rate": await correction_rate(),
        "geographic_precision": await geographic_precision(),
        "adoption": await adoption(),
        "reliability": await reliability(),
        "availability": await availability(),
        "source_health": await source_health(),
        "note": f"Computed on {config.ENV} data. Alert precision, correction rate, geographic precision and adoption need analysts using the system; they stay empty until then.",
    }
