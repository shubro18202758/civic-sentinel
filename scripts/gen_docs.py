"""Generates docs/API.md, docs/openapi.json and docs/SCHEMA.md from the running code, so the reference cannot drift. Run: PYTHONPATH=. .venv/bin/python scripts/gen_docs.py"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("CIVIC_SCHEDULER", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from civic import auth, config  # noqa: E402
from civic.api import app  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = {("POST", "/api/auth/login"), ("GET", "/api/meta"), ("GET", "/api/health")}
ROLE_ORDER = ["viewer", "department_user", "analyst", "municipal_admin", "admin"]
SHORT = {"viewer": "V", "department_user": "D", "analyst": "An", "municipal_admin": "M", "admin": "Ad"}


def permission_of(route) -> str | None:
    for dep in route.dependant.dependencies:
        if getattr(dep.call, "permission", None):
            return dep.call.permission
    return None


def api_md() -> str:
    rows = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or not hasattr(route, "dependant") or path.startswith("/api/docs") or path == "/api/openapi.json":
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            perm = permission_of(route)
            if (method, path) in PUBLIC:
                who = "public"
            elif path == "/api/metrics":
                who = "Ad, or metrics token"
            elif perm is None:
                who = "any signed-in user"
            else:
                who = ", ".join(SHORT[r] for r in ROLE_ORDER if r in auth.PERMISSIONS[perm])
            doc = " ".join((route.endpoint.__doc__ or route.name).split())
            rows.append((path, method, who, perm or "", doc))
    rows.sort(key=lambda r: (r[0], r[1]))
    head = [
        "# API reference",
        "",
        "Generated from the code by `scripts/gen_docs.py`; `docs/openapi.json` has the full request and response schemas.",
        "",
        "Send `Authorization: Bearer <token>` (from `POST /api/auth/login`) on everything except the three public routes. The server enforces the permission on every route; `tests/test_authz.py` walks this route table and fails if a route has none.",
        "",
        "Roles: **V** viewer, **D** department user (scoped to their department's categories everywhere), **An** analyst, **M** municipal administrator, **Ad** system administrator.",
        "",
        "Analytic routes accept `days=N` or `date_from=YYYY-MM-DD&date_to=YYYY-MM-DD` and `data=live|all|synthetic` (default `live`; synthetic records never enter live figures).",
        "",
        f"{len(rows)} operations.",
        "",
        "| Method | Path | Roles | What it does |",
        "|---|---|---|---|",
    ]
    body = [f"| {m} | `{p}` | {w} | {d.replace('|', '/')} |" for p, m, w, _, d in rows]
    tail = [
        "",
        "## Permissions",
        "",
        "| Permission | Roles |",
        "|---|---|",
        *[f"| `{p}` | {', '.join(r for r in ROLE_ORDER if r in roles)} |" for p, roles in sorted(auth.PERMISSIONS.items())],
        "",
        "## Shapes worth knowing",
        "",
        "- `GET /api/records` filters: `q, category, issue_type, content_type, sentiment, intent, language, source, area, review_status, flag, relevant, max_confidence, cluster, duplicates, ids, sort (newest|oldest|least_confident|most_severe), page, size`. Each item carries every prediction with its probability, the reviewer's corrections in `corrected`, the values to display in `effective`, `locations[]` with `method`, and `review_reasons[]`.",
        "- `POST /api/records/{id}/review` body: `{review_status, primary_category?, issue_type?, sentiment?, intent?, language?, flags?, note}`. Originals are never overwritten.",
        "- `POST /api/records/{id}/locations` body: `{entity_id, action: confirm|reject|add, note}`.",
        "- `GET /api/alerts` item: `{kind, severity, status, title, condition, window_from, window_to, category, area, department, metrics{observed, baseline, expected, zscore, n, sources}, confidence, flags[], occurrences, evidence_ids[], notes[]}`.",
        "- `GET /api/emerging` item: `{kind: phrase_burst|novel_cluster, title, what_is_new, score, n, observed, expected, categories[], areas[{name,n}], languages[], evidence_ids[], samples[{id,text}], first_seen, window_hours, baseline_days, department}`. `samples` is empty for roles without `records.read`.",
        "- `POST /api/reports/generate` body: `{period: daily|weekly|monthly}` or `{date_from, date_to}`, plus `data`. `GET /api/reports/{id}/download?format=md|html|pdf`.",
        "- `POST /api/admin/deletions` body: `{kind: record|url|source, reference, reason, confirm?}`.",
        "- `PUT /api/admin/taxonomy` body: `{categories{id: description}, issue_types{category: {id: description}}, departments{name: [category ids]}}`.",
    ]
    return "\n".join(head + body + tail) + "\n"


COMMENTS = {
    "sources": "Connector configuration and current health.",
    "source_runs": "One row per connector run, with per-feed outcomes in `detail`.",
    "source_feed_state": "Conditional-GET validators and back-off per feed URL.",
    "records": "Source evidence: original text with handles redacted, provenance, retention expiry. Never overwritten by analysis or review.",
    "analyses": "Derived labels with a probability per prediction, model versions, raw model answers, embedding.",
    "analysis_failures": "Records the pipeline could not finish, by kind (processing or infrastructure); feeds the reliability metric.",
    "record_locations": "One row per (record, place) with evidence method and review status (model, confirmed, rejected, added).",
    "gazetteer": "The geographic directory: names in three scripts, aliases, kind, representative point, ward.",
    "ward_boundaries": "Optional ward polygons (GeoJSON) uploaded by an administrator.",
    "reviews": "Append-only reviewer decisions.",
    "record_review_state": "Current effective review status, corrections and flags.",
    "alert_rules": "Configurable rule parameters.",
    "alerts": "One row per situation, with metrics, evidence, flags, status history and how often it recurred.",
    "emerging_topics": "Phrase bursts and novel clusters with their numbers and evidence.",
    "summaries": "Grounded department summaries with verified citations and grounding counts.",
    "reports": "Stored reports as Markdown plus the statistics they were built from.",
    "users": "Accounts, password hashes (PBKDF2), lockout state.",
    "audit_log": "Hash-chained record of privileged actions, logins, exports and configuration changes.",
    "settings": "Key-value operating settings (retention, taxonomy, notifications, migrations).",
    "evaluations": "History of evaluation runs.",
    "gold_labels": "Labels used only for evaluation: authored, AI-annotated or reviewer-annotated, per set and annotator.",
    "annotation_sets": "Labelling sets.",
    "annotation_tasks": "Records drawn into a labelling set.",
    "deletion_requests": "Register of data-subject, source-terms and retention deletions.",
    "erasure_tombstones": "Hashes that stop an erased item from being re-ingested.",
    "notifications": "Delivery log for webhook and email alerts.",
    "heartbeats": "One row every five minutes the service is up; gaps are downtime.",
}


def schema_md() -> str:
    """Reads the live catalog, so ALTERs are included."""
    import asyncio

    from civic import db

    async def read():
        await db.init_schema()
        cols = await db.fetch(
            "SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name, ordinal_position"
        )
        await db.close()
        return cols

    cols = asyncio.run(read())
    by_table: dict[str, list] = {}
    for c in cols:
        by_table.setdefault(c["table_name"], []).append(c)
    out = [
        "# Database schema",
        "",
        "Generated from the live catalog by `scripts/gen_docs.py`. Source of truth: `civic/schema.sql` (idempotent; an existing pilot database upgrades in place on start). Data migrations are in `civic/db.py`.",
        "",
        "Source evidence (`records`), derived labels (`analyses`) and human judgement (`reviews`, `record_review_state`, `record_locations.status`) are separate tables, as PRD 9.2 requires.",
        "",
    ]
    order = [t for t in COMMENTS if t in by_table] + sorted(set(by_table) - set(COMMENTS))
    for t in order:
        out += [f"## {t}", "", COMMENTS.get(t, ""), "", "| Column | Type | Null | Default |", "|---|---|---|---|"]
        for c in by_table[t]:
            kind = c["udt_name"] if c["data_type"] in ("USER-DEFINED", "ARRAY") else c["data_type"]
            default = re.sub(r"::[a-z ]+", "", c["column_default"] or "")[:50]
            out.append(f"| {c['column_name']} | {kind} | {'yes' if c['is_nullable'] == 'YES' else 'no'} | {default} |")
        out.append("")
    return "\n".join(out)


def _row(name: str, b: dict) -> str:
    return f"| {name} | {b['n']} | {b['category_macro_f1']:.2f} / {b['category_accuracy']:.2f} | {b['sentiment_macro_f1']:.2f} / {b['sentiment_accuracy'] if b['sentiment_accuracy'] is not None else 0:.2f} | {b['intent_macro_f1']:.2f} / {b['intent_accuracy'] if b['intent_accuracy'] is not None else 0:.2f} | {(b['language_accuracy'] or 0):.2f} | {b['relevance_f1']:.2f} | {f'{b["location_recall"]:.2f}' if b['location_recall'] is not None else '-'} |"


def eval_block(e: dict, *, short: bool = False) -> str:
    head = ["| Slice | n | Category F1 / acc | Sentiment F1 / acc | Intent F1 / acc | Language acc | Relevance F1 | Location recall |", "|---|---|---|---|---|---|---|---|"]
    ov = e["overall"]
    test, dev = e["sets"].get("rajkot-silver-test") or {}, e["sets"].get("rajkot-silver-dev") or {}
    t = test.get("overall") or {}
    lines = [f"Run of {e['generated_at'][:10]}, prompt version {e['models'].get('prompt')}.", ""]
    if test.get("n"):
        lines += [
            f"**Real Rajkot records, held-out half.** {test['n']} records sampled across sources and labelled blind by an AI annotator (Claude), not by qualified reviewers. The other {dev.get('n', 0)} were used while refining the questions and are not reported as the result. Only {t['n_civic']} of these {test['n']} are civic and almost all of those are news, so this measures reading the news accurately, not reading citizens' complaints.",
            "",
            *head,
            _row("overall", t),
            *[_row({"en": "English", "gu": "Gujarati", "hi": "Hindi", "mixed": "code-mixed", "unknown": "unknown"}.get(k, k), v) for k, v in test["by_language"].items()],
            "",
            f"Relevance precision {t['relevance_precision']}, recall {t['relevance_recall']}. Issue type accuracy {t['issue_type_accuracy']} on {t['issue_type_n']} records; kind-of-text accuracy {t['content_type_accuracy']}. Macro-F1 runs over the labels present, some with very few examples, so accuracy is the steadier number. Gates on this set: category {'pass' if test['gates']['category_gate_0_80'] else 'not met'}, sentiment {'pass' if test['gates']['sentiment_gate_0_75'] else 'not met'}.",
            "",
        ]
    lines += [
        f"**Labelled synthetic set.** {e['n']} posts authored with their labels: every language, script, category, intent and sentiment, with sarcasm, negation, news style, multi-issue posts and near-duplicates. It validates the contract and the languages, not production accuracy, because the labels were written with the posts.",
        "",
        *head,
        _row("overall", ov),
        *[_row({"en": "English", "gu": "Gujarati", "hi": "Hindi", "mixed": "code-mixed"}.get(k, k), v) for k, v in e["by_language"].items()],
    ]
    if e.get("romanized"):
        lines.append(_row("romanised gu/hi", e["romanized"]))
    if not short:
        lines += [*[_row(k.replace("_", " "), v) for k, v in (e.get("by_content_type") or {}).items()]]
    g = e["gates"]
    ml, nd = e.get("multi_label") or {}, e.get("near_duplicates") or {}
    lines += [
        "",
        f"Gates on this set: category macro-F1 {ov['category_macro_f1']:.2f} against 0.80 ({'pass' if g['category_gate_0_80'] else 'not met'}); sentiment macro-F1 {ov['sentiment_macro_f1']:.2f} against 0.75 ({'pass' if g['sentiment_gate_0_75'] else 'not met'}). Sentiment is scored on civic records with a definite gold label; the strict five-label figure, which also counts the three posts whose gold label is 'uncertain', is {ov['sentiment_macro_f1_strict']:.2f}. Accuracy is shown beside macro-F1 because macro-F1 on 240 posts is dominated by its rarest classes.",
    ]
    if not short:
        lines += [
            f"Multi-issue posts: a second gold service was found in {ml.get('secondary_found')} of {ml.get('n')}. Translated pairs: {nd.get('clustered')} of {nd.get('n')} posts share a cluster with their partner; {nd.get('posts_merged_wrongly')} other posts were merged wrongly. Location precision {ov['location_precision']} over {ov['location_predictions']} sub-city assignments. Complaint-versus-other macro-F1 {ov['complaint_vs_other_f1']}.",
            "",
        ]
    lines += ["", f"**Deployment status.** {e['deployment_status']}"]
    return "\n".join(lines)


def pilot_block() -> str:
    import asyncio

    from civic import db

    async def read():
        row = await db.fetchrow(
            """SELECT count(*) FILTER (WHERE NOT r.synthetic) AS live, count(a.record_id) FILTER (WHERE NOT r.synthetic) AS analysed, count(a.record_id) FILTER (WHERE NOT r.synthetic AND a.relevant) AS relevant,
               count(DISTINCT a.dedupe_cluster) FILTER (WHERE NOT r.synthetic AND a.relevant) AS clusters, count(DISTINCT r.source_id) FILTER (WHERE NOT r.synthetic) AS sources, count(*) FILTER (WHERE r.synthetic) AS synthetic
               FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE r.deleted_at IS NULL"""
        )
        alerts = await db.fetchval("SELECT count(*) FROM alerts WHERE group_key IS NOT NULL AND data_scope='live'")
        topics = await db.fetchval("SELECT count(*) FROM emerging_topics WHERE status='active'")
        summ = await db.fetchrow(
            "SELECT count(*) FILTER (WHERE NOT insufficient) AS grounded, count(*) FILTER (WHERE insufficient) AS thin FROM (SELECT DISTINCT ON (department) insufficient FROM summaries WHERE data_scope='live' AND days=7 ORDER BY department, generated_at DESC) s"
        )
        await db.close()
        return row, alerts, topics, summ

    row, alerts, topics, summ = asyncio.run(read())
    return (
        f"Running now, on live data only: {row['live']:,} records from {row['sources']} sources, {row['analysed']:,} analysed, {row['relevant']:,} about civic services ({row['clusters']:,} independent reports), {alerts} alerts raised, {topics} emerging topics active, and {summ['grounded']} department summaries written with {summ['thin']} declined for thin evidence. "
        f"The {row['synthetic']} labelled synthetic posts are kept apart. Evaluation is in section 11; `docs/PILOT_REPORT.md` has the current indicators."
    )


def fill(path: Path, tag: str, body: str) -> None:
    text = path.read_text()
    new = re.sub(rf"<!-- {tag}:START -->.*?<!-- {tag}:END -->", lambda _: f"<!-- {tag}:START -->\n{body}\n<!-- {tag}:END -->", text, flags=re.S)
    path.write_text(new)


def sync_blocks() -> None:
    latest = ROOT / "eval" / "latest.json"
    if latest.exists():
        e = json.loads(latest.read_text())
        fill(ROOT / "docs" / "SYSTEM.md", "EVAL", eval_block(e))
        if (ROOT / "README.md").exists():
            fill(ROOT / "README.md", "EVAL", eval_block(e, short=True))
    fill(ROOT / "docs" / "SYSTEM.md", "PILOT", pilot_block())
    n = sum(
        len(r.methods - {"HEAD", "OPTIONS"})
        for r in app.routes
        if getattr(r, "path", "").startswith("/api/") and hasattr(r, "dependant") and not r.path.startswith("/api/docs") and r.path != "/api/openapi.json"
    )
    words = {71: "Seventy-one", 72: "Seventy-two", 73: "Seventy-three", 74: "Seventy-four", 75: "Seventy-five"}
    system = ROOT / "docs" / "SYSTEM.md"
    system.write_text(re.sub(r"^\S+ operations, each with a declared permission", f"{words.get(n, n)} operations, each with a declared permission", system.read_text(), flags=re.M))


if __name__ == "__main__":
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "API.md").write_text(api_md())
    (ROOT / "docs" / "openapi.json").write_text(json.dumps(app.openapi(), indent=1, ensure_ascii=False))
    if config.DSN:
        (ROOT / "docs" / "SCHEMA.md").write_text(schema_md())
        sync_blocks()
    print("docs written")
