"""Daily, weekly, monthly and custom-period reports (PRD FR-10), in Markdown, HTML and PDF."""

from __future__ import annotations

import asyncio
import datetime as dt
import html as html_lib
import json
import logging
import re

from . import analytics, db, emerging, taxonomy
from .models_client import Unavailable, generator
from .scope import Window, current, window_of

log = logging.getLogger("civic.reports")
PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
EXEC_SYS = (
    "You write a 90-120 word executive summary for municipal administrators from the JSON statistics given. Use only the numbers present, exactly as written; "
    "name the window; say that online feedback is not a representative poll; recommend nothing beyond 'investigate'. Plain prose, no markdown."
)


def _plain(text: str | None) -> str:
    """A public excerpt inside a report: one line, and no characters that Markdown would turn into a link, image or table."""
    return re.sub(r"[\[\]()!|`*_<>#]", " ", (text or "").replace("\n", " "))[:180]


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(100 * x)}%"


def _numbers_in(obj) -> set[str]:
    return {m.replace(",", "").rstrip(".") for m in NUM_RE.findall(json.dumps(obj, default=str))}


def grounded_numbers(text: str, stats: dict) -> tuple[bool, list[str]]:
    """Every number in generated prose must appear in the statistics it was written from."""
    allowed = _numbers_in(stats) | {"0", "1", "2"}
    bad = [m for m in (x.replace(",", "").rstrip(".") for x in NUM_RE.findall(text)) if m not in allowed and not ("." in m and m.rstrip("0").rstrip(".") in allowed)]
    return not bad, bad


def fallback_summary(label: str, ov: dict, deps: list[dict], stats: dict) -> str:
    t = ov["totals"]
    top = ", ".join(f"{c['category'].replace('_', ' ')} ({c['count']})" for c in ov["categories"][:3]) or "no category"
    busiest = next((d["department"] for d in deps if d["count"]), None)
    return (
        f"In {label}, {t['relevant']} independent civic reports were found among {t['analyzed']} analysed records from {t['sources']} sources. "
        f"The largest categories were {top}" + (f", and {busiest} received the most feedback" if busiest else "") + f". The negative share was {stats['negative_share_pct']}. "
        f"{len(stats['alerts'])} alerts were raised for human verification. Online feedback is not a representative poll of Rajkot residents; these are signals to investigate, not findings."
    )


async def _coverage(w: Window) -> dict:
    s = current()
    syn = {"live": "AND NOT r.synthetic", "synthetic": "AND r.synthetic", "all": ""}[s.data]
    sources = await db.fetch(
        f"""SELECT s.id, s.name, s.kind, s.enabled, s.last_status,
              (SELECT count(*) FROM records r WHERE r.source_id=s.id AND r.deleted_at IS NULL AND COALESCE(r.published_at, r.ingested_at) > $1 AND COALESCE(r.published_at, r.ingested_at) <= $2 {syn}) AS records,
              (SELECT count(*) FROM source_runs x WHERE x.source_id=s.id AND x.started_at > $1 AND x.started_at <= $2) AS runs,
              (SELECT count(*) FROM source_runs x WHERE x.source_id=s.id AND x.started_at > $1 AND x.started_at <= $2 AND x.status IN ('error','cooldown')) AS failed_runs
            FROM sources s ORDER BY records DESC""",
        w.start,
        w.end,
    )
    backlog = await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL")
    return {"sources": [dict(r) for r in sources], "backlog": backlog}


async def generate_report(period: str = "weekly", w: Window | None = None, *, actor: str = "system") -> dict:
    await taxonomy.refresh()
    if w is None:
        w = window_of(PERIOD_DAYS.get(period, 7))
    prev = w.previous()
    # Each report carries summaries of its own window. Unchanged evidence costs no model call.
    for dept in taxonomy.departments():
        await analytics.department_summary(dept, w)
    ov, ov_prev, deps, g, cov, topics = await asyncio.gather(
        analytics.overview(w), analytics.overview(prev), analytics.departments(w), analytics.geo(w), _coverage(w), emerging.list_topics("active", 12)
    )
    alerts = await db.fetch(
        f"""SELECT * FROM alerts WHERE COALESCE(last_triggered_at, created_at) > $1 AND COALESCE(last_triggered_at, created_at) <= $2 AND status <> 'dismissed' AND ($3::text='all' OR data_scope=$3)
            ORDER BY {analytics.SEVERITY_ORDER}, COALESCE(last_triggered_at, created_at) DESC LIMIT 25""",
        w.start,
        w.end,
        current().data,
    )
    t = ov["totals"]
    sent_total = sum(ov["sentiment"].values())
    stats = {
        "window": w.label,
        "relevant_reports": t["relevant"],
        "analysed_records": t["analyzed"],
        "sources": t["sources"],
        "negative_share_pct": _pct(ov["sentiment"].get("negative", 0) / sent_total if sent_total else None),
        "sentiment": ov["sentiment"],
        "intent": ov["intent"],
        "languages": ov["languages"],
        "top_categories": [{"category": c["category"], "reports": c["count"], "negative_share_pct": _pct(c["negative_share"])} for c in ov["categories"][:6]],
        "departments": [{"department": d["department"], "reports": d["count"], "previous": d["prev_count"]} for d in deps if d["count"] or d["prev_count"]],
        "alerts": [{"title": a["title"], "severity": a["severity"]} for a in alerts[:8]],
        "located_reports": g["coverage"]["located"],
        "located_pct": f"{g['coverage']['pct']}%",
    }
    try:
        exec_sum = (await generator.text(EXEC_SYS, json.dumps(stats, ensure_ascii=False), max_tokens=300)).strip()
        ok, bad = grounded_numbers(exec_sum, stats)
        if not ok or not exec_sum:
            log.warning("executive summary used numbers not in the statistics (%s); using the rule-based summary", bad[:5])
            exec_sum = fallback_summary(w.label, ov, deps, stats)
    except Unavailable:
        exec_sum = fallback_summary(w.label, ov, deps, stats)

    now = dt.datetime.now(dt.timezone.utc)
    scope_note = {"live": "live sources only", "all": "live sources plus the labelled synthetic demonstration set", "synthetic": "the synthetic demonstration set only; not RMC data"}[current().data]
    md = [
        f"# Civic Sentinel {period} report: {w.start.date()} to {w.end.date()}",
        "",
        f"*Generated {now.isoformat(timespec='minutes')} UTC by {actor}. Window: {w.label}. Data: {scope_note}. Denominator: {t['relevant']} independent civic reports ({t['relevant_posts']} posts, {t['analyzed']} records analysed).*",
        "",
        "## Executive summary",
        "",
        exec_sum,
        "",
        "## Sentiment and intent trends",
        "",
        "| Sentiment | This window | Previous window | Share now |",
        "|---|---|---|---|",
    ]
    for k in ("negative", "neutral", "positive", "mixed", "uncertain"):
        n = ov["sentiment"].get(k, 0)
        md.append(f"| {k} | {n} | {ov_prev['sentiment'].get(k, 0)} | {_pct(n / sent_total) if sent_total else 'n/a'} |")
    intent_total = sum(ov["intent"].values())
    md += ["", "| Intent | This window | Previous window | Share now |", "|---|---|---|---|"]
    for k in ("complaint", "suggestion", "appreciation", "question", "general", "other"):
        n = ov["intent"].get(k, 0)
        md.append(f"| {k} | {n} | {ov_prev['intent'].get(k, 0)} | {_pct(n / intent_total) if intent_total else 'n/a'} |")
    if len(ov["series"]) >= 3:
        md += ["", "| Day | Reports | Negative | Complaints |", "|---|---|---|---|"] + [f"| {x['date']} | {x['total']} | {x['negative']} | {x['complaints']} |" for x in ov["series"][-31:]]
    md += [
        "",
        "## Department-wise issue breakdown",
        "",
        "| Department | This window | Previous | Change | Negative share | Needs verification | Recurring issue types |",
        "|---|---|---|---|---|---|---|",
    ]
    for d in deps:
        change = f"{d['delta_pct']}%" if d["delta_pct"] is not None else "n/a"
        issues = ", ".join(f"{(i['issue_type'] or 'unspecified').replace('_', ' ')} ({i['count']})" for i in d["top_issues"][:3]) or "-"
        md.append(f"| {d['department']} | {d['count']} | {d['prev_count']} | {change} | {_pct(d['negative_share'])} | {d['needs_review']} | {issues} |")
    md += ["", "## Emerging and recurring concerns", ""]
    md += [
        f"- **New topic** {x['title']}: {x['n']} independent reports, score {x['score']:.1f} ({x['kind'].replace('_', ' ')}). Evidence: {', '.join('rec:' + str(i) for i in (x['evidence_ids'] or [])[:6])}"
        for x in topics
    ] or ["- No emerging topic is active."]
    md += [
        f"- **{a['severity'].upper()}** {a['title']}: {a['condition']} Status {a['status']}. Evidence: {', '.join('rec:' + str(i) for i in (a['evidence_ids'] or [])[:6]) or 'none'}"
        for a in alerts
        if a["kind"] != "source_failure"
    ] or ["- No alert in the window."]
    c = g["coverage"]
    md += [
        "",
        "## Geographic findings",
        "",
        f"Location coverage: {c['located']} of {c['total']} independent reports name a place inside the city ({c['pct']}%); {c['city_only']} say only Rajkot and {c['unlocated']} give no location. {g['note']}",
        "",
    ]
    md += [
        f"- {a['name']} ({a['kind']}): {a['count']} reports, {a['negative']} negative; location explicit {a['explicit']}, metadata {a['metadata']}, inferred {a['inferred']}, reviewer-verified {a['human']}"
        for a in g["areas"][:12]
    ] or ["- No located reports in the window."]
    md += ["", "## Department summaries (evidence-linked)", ""]
    sections: dict[str, str] = {}
    investigate: list[str] = []
    evidence_md: dict[str, list[str]] = {}
    for d in deps:
        s = d["summary"]
        block = [f"### {d['department']}", "", (s["text"] if s else "No summary generated yet."), ""]
        for p in d["priorities"]:
            ids = ", ".join("rec:" + str(i) for i in p["evidence_ids"])
            block.append(f"- Investigate: **{p['title']}**. {p['reason']} ({ids})")
            investigate.append(f"{d['department']}: **{p['title']}**. {p['reason']} ({ids})")
        if d["uncertain"]:
            block.append(f"- Uncertain or conflicting: {d['needs_review']} records await verification and {d['unclear_sentiment']} have mixed or unclear sentiment.")
        block.append("")
        sections[d["department"]] = "\n".join(block)
        md += block
        if d["representative"]:
            evidence_md[d["department"]] = [
                f"- [rec:{r['id']}] {(r['published_at'] or '')[:10]} {r['sentiment']}: {_plain(r['content_text'])}" + (f" ([source]({r['source_url']}))" if r.get("source_url") else "")
                for r in d["representative"][:3]
            ]
    md += ["## Representative evidence records", ""]
    for dept, lines in evidence_md.items():
        md += [f"### {dept}", "", *lines, ""]
    if not evidence_md:
        md += ["No evidence records in the window.", ""]
    md += ["## Recommended areas for human investigation", ""]
    for a in alerts:
        if a["severity"] in ("high", "medium") and a["kind"] != "source_failure":
            investigate.append(f"{a['department'] or 'Citywide'}: **{a['title']}**. {a['condition']} ({', '.join('rec:' + str(i) for i in (a['evidence_ids'] or [])[:4])})")
    md += [f"{i}. {x}" for i, x in enumerate(investigate[:15], 1)] or ["No item reached the threshold in this window."]
    md += [
        "",
        "These are signals to verify, not findings that a service failed. No complaint is filed and no action is taken automatically.",
        "",
        "## Data coverage and limitations",
        "",
        "| Source | Records in window | Runs | Failed runs | Status now |",
        "|---|---|---|---|---|",
    ]
    md += [f"| {s['name']} | {s['records']} | {s['runs']} | {s['failed_runs']} | {s['last_status'] or ('off' if not s['enabled'] else '-')} |" for s in cov["sources"] if s["enabled"] or s["records"]]
    off = [s["name"] for s in cov["sources"] if not s["enabled"]]
    md += [
        "",
        f"- Languages among reports: {', '.join(f'{k} {v}' for k, v in ov['languages'].items()) or 'none'}. Awaiting analysis now: {cov['backlog']} records.",
        "- Not collected unless RMC procures access: X, Instagram, Facebook. " + (f"Configured but off: {', '.join(off)}." if off else ""),
        "- Near-duplicate clusters count once; records a reviewer marked irrelevant, excluded, duplicate, misleading or low quality are out; reviewer corrections override model labels.",
        "- Points are gazetteer centroids (approximate). Ward attribution needs the official RMC ward map.",
        "- Model labels carry calibrated probabilities but are not human-verified unless marked so. This is observable online feedback, not a representative poll of Rajkot residents.",
    ]
    markdown = "\n".join(md)
    data = {"stats": stats, "department_sections": sections, "department_evidence": {k: "\n".join(v) for k, v in evidence_md.items()}, "coverage": {"located": c["located"], "total": c["total"]}}
    rid = await db.fetchval(
        "INSERT INTO reports(period,window_from,window_to,markdown,data,data_scope,generated_by) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id",
        period,
        w.start,
        w.end,
        markdown,
        json.loads(json.dumps(data, default=str)),
        current().data,
        actor,
    )
    return {"id": rid, "period": period, "markdown": markdown, "window_from": w.start.isoformat(), "window_to": w.end.isoformat()}


def scoped_markdown(report: dict, user: dict) -> str:
    """What a role may read of a stored report. Department users get their department; viewers get no source excerpts."""
    md = report["markdown"]
    role = user["role"]
    if role == "department_user" and not user.get("department"):
        return md.split("\n", 1)[0] + "\n\nNo department is assigned to this account."
    if role == "department_user":
        data = report.get("data") or {}
        title = md.split("\n", 1)[0]
        section = (data.get("department_sections") or {}).get(user["department"], f"### {user['department']}\n\nNo section for this department in this report.")
        evidence = (data.get("department_evidence") or {}).get(user["department"], "")
        return "\n\n".join(
            x
            for x in [
                title,
                f"*Department view for {user['department']}. The citywide report is available to municipal administrators.*",
                section,
                "## Representative evidence records\n\n" + evidence if evidence else "",
                "Online feedback is not a representative poll of Rajkot residents.",
            ]
            if x
        )
    if role == "viewer":
        return re.sub(
            r"## Representative evidence records.*?(?=## Recommended areas)",
            "## Representative evidence records\n\nSource excerpts are available to analysts and department users.\n\n",
            md,
            flags=re.S,
        )
    return md


PDF_CSS = """
@page { size: A4; margin: 18mm 16mm; @bottom-center { content: "Civic Sentinel | not a representative poll | page " counter(page); font-size: 8pt; color: #555; } }
body { font-family: "Noto Sans", "Lohit Gujarati", "Noto Sans Gujarati", "Lohit Devanagari", "Noto Sans Devanagari", "Rekha", FreeSans, sans-serif; font-size: 10pt; line-height: 1.4; color: #182230; }
h1 { font-size: 17pt; margin: 0 0 6pt; } h2 { font-size: 13pt; margin: 14pt 0 5pt; border-bottom: 1px solid #ccd; padding-bottom: 2pt; } h3 { font-size: 11pt; margin: 10pt 0 3pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 8.5pt; } th, td { border: 1px solid #cfd6de; padding: 3pt 4pt; text-align: left; vertical-align: top; } th { background: #eef1f5; }
li { margin: 2pt 0; } a { color: #1d4ed8; }
"""


SAFE_HEAD = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"


def render_html(markdown_text: str, title: str) -> str:
    """Reports quote public text, so nothing in them may load, link to a script or run: raw HTML is escaped, image syntax is switched off, only web links survive."""
    import markdown as md_lib

    converter = md_lib.Markdown(extensions=["tables", "sane_lists"])
    for pattern in ("image_link", "image_reference", "short_image_ref", "autolink", "automail"):
        if pattern in converter.inlinePatterns:
            converter.inlinePatterns.deregister(pattern)
    body = converter.convert(html_lib.escape(markdown_text, quote=False))
    body = re.sub(r"<a\b(?![^>]*\bhref=\"https?://)[^>]*>", "<a>", body)
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8">{SAFE_HEAD}<title>{html_lib.escape(title)}</title><style>{PDF_CSS}</style></head><body>{body}</body></html>'


def render_pdf(markdown_text: str, title: str) -> bytes:
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    class NoFetch(URLFetcher):
        """A report is rendered from text and fonts on this machine; it never reaches out to a URL."""

        def fetch(self, url, headers=None):
            raise ValueError(f"external resource refused: {str(url)[:80]}")

    return HTML(string=render_html(markdown_text, title), url_fetcher=NoFetch()).write_pdf()


async def report_series_snapshot() -> dict:
    """Historical comparison across stored reports of one period: how the headline numbers moved between runs."""
    rows = await db.fetch("SELECT id, period, window_from, window_to, data, data_scope FROM reports ORDER BY window_to DESC LIMIT 60")
    out = []
    for r in rows:
        st = (r["data"] or {}).get("stats") or {}
        if st:
            out.append(
                {
                    "id": r["id"],
                    "period": r["period"],
                    "window_from": r["window_from"].isoformat(),
                    "window_to": r["window_to"].isoformat(),
                    "data_scope": r["data_scope"],
                    "relevant_reports": st.get("relevant_reports"),
                    "negative_share_pct": st.get("negative_share_pct"),
                    "alerts": len(st.get("alerts") or []),
                    "located_pct": st.get("located_pct"),
                }
            )
    return {"items": out}
