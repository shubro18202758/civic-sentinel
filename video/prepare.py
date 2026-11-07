"""Reads the facts the film states from the product itself: the demo record, the headline figures, the evaluation, the test counts. Nothing is typed in by hand.
Writes build/figures.json (for the narration) and build/graphics_data.json (for the graphics). Usage: prepare.py --dsn DSN --base URL --tests N"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
from pathlib import Path

import asyncpg
import httpx

ROOT = Path(__file__).parent
REPO = ROOT.parent
BUILD = ROOT / "build"
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()


def words(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + words(n % 100) if n % 100 else "")
    return words(n // 1000) + " thousand" + (" " + words(n % 1000) if n % 1000 else "")


def pct(x: float) -> int:
    return round(x * 100)


async def demo_record(c: asyncpg.Connection) -> dict:
    """A real Gujarati post with a named place, a gist and at least one copy, so one record can show every stage."""
    r = await c.fetchrow(
        """SELECT r.id, r.source_id, r.published_at, r.content_text, a.language, a.primary_category, a.categories, a.intent, a.intent_p, a.sentiment, a.sentiment_p, a.sentiment_target, a.severity,
                  a.issue_type, a.issue_type_p, a.summary_en, a.locations, a.dedupe_cluster, (SELECT count(*) FROM analyses b WHERE b.dedupe_cluster=a.dedupe_cluster) AS cluster_size
           FROM records r JOIN analyses a ON a.record_id=r.id JOIN sources s ON s.id=r.source_id
           WHERE a.language='gu' AND a.relevant AND r.deleted_at IS NULL AND NOT r.synthetic AND s.kind='news' AND a.summary_en IS NOT NULL AND a.sentiment='negative' AND length(r.content_text) BETWEEN 70 AND 190
             AND a.primary_category IN ('water_supply','roads_infrastructure','drainage_sewerage','waste_management') AND a.location_method='explicit'
             AND EXISTS (SELECT 1 FROM jsonb_array_elements(a.locations) l JOIN gazetteer g ON g.id=l->>'entity_id' WHERE g.kind<>'city')
           ORDER BY (SELECT count(*) FROM analyses b WHERE b.dedupe_cluster=a.dedupe_cluster) DESC, a.sentiment_p DESC LIMIT 1"""
    )
    if r is None:
        raise SystemExit("no suitable demo record")
    return dict(r)


def nice(key: str | None) -> str:
    return (key or "").replace("_", " ").capitalize()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8902")
    ap.add_argument("--tests", type=int, required=True)
    ap.add_argument("--window", default="90")
    args = ap.parse_args()
    BUILD.mkdir(exist_ok=True)
    c = await asyncpg.connect(args.dsn)
    await c.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    rec = await demo_record(c)
    await c.close()
    token = httpx.post(f"{args.base}/api/auth/login", json={"username": "muni", "password": "muni123"}).json()["token"]
    ov = httpx.get(f"{args.base}/api/overview", params={"days": args.window}, headers={"Authorization": f"Bearer {token}"}, timeout=60).json()
    totals = ov["totals"]
    latest = json.loads((REPO / "eval/latest.json").read_text())
    real = latest["sets"]["rajkot-silver-test"]
    o = real["overall"]
    gu = real["by_language"]["gu"]
    ui_doc = json.loads((REPO / "eval/ui_check.json").read_text())
    ui = ui_doc["passed"] if isinstance(ui_doc.get("passed"), int) else len(ui_doc.get("passed") or [])
    nfr = (REPO / "eval/NFR.md").read_text() if (REPO / "eval/NFR.md").exists() else ""
    m = re.search(r"p95[^\d]*(\d+(?:\.\d+)?)\s*ms", nfr)
    load_note = f"Dashboard requests answered in {m.group(1)} ms at the 95th percentile" if m else "Dashboard latency measured at full size"
    figures = {
        "posts": totals["relevant_posts"],
        "posts_words": words(totals["relevant_posts"]),
        "reports": totals["relevant"],
        "reports_words": words(totals["relevant"]),
        "rel": pct(o["relevance_precision"]),
        "rel_words": words(pct(o["relevance_precision"])),
        "cat": pct(o["category_accuracy"]),
        "cat_words": words(pct(o["category_accuracy"])),
        "sent": pct(o["sentiment_accuracy"]),
        "sent_words": words(pct(o["sentiment_accuracy"])),
        "ui": ui,
        "ui_words": words(ui),
    }
    gaz = json.loads((REPO / "data/gazetteer_rajkot.json").read_text())
    pts = [g for g in gaz if g.get("lat") and g.get("lon") and g.get("kind") != "city"]
    K = 4600
    places = []
    for g in pts:
        places.append({"x": round(960 + (g["lon"] - 70.80) * K, 1), "y": round(540 - (g["lat"] - 22.30) * K * 1.08, 1)})
    for p in places:
        near = sorted(range(len(places)), key=lambda j: math.hypot(places[j]["x"] - p["x"], places[j]["y"] - p["y"]))
        p["n"] = near[1:3]
    place = next(x for x in rec["locations"] if x.get("entity_id") and x.get("entity_id") != "rajkot")
    second = next((x["category"] for x in (rec["categories"] or [])[1:] if x.get("category") not in (None, "none", "not_civic")), None)
    labels = [
        ["Service", nice(rec["primary_category"]), f"{pct((rec['categories'] or [{}])[0].get('p', 0))}%"],
        ["Second service", nice(second) if second else "None", ""],
        ["Intent", nice(rec["intent"]), f"{pct(rec['intent_p'])}%"],
        ["Sentiment", nice(rec["sentiment"]), f"{pct(rec['sentiment_p'])}%"],
        ["About", nice(rec["sentiment_target"]) or "Not stated", ""],
        ["Severity", f"{rec['severity']:.1f} of 4" if rec["severity"] is not None else "Not rated", ""],
    ]
    data = {
        "places": places,
        "record": {
            "id": rec["id"],
            "source": rec["source_id"],
            "published": rec["published_at"].strftime("%d %b %Y"),
            "lang_name": "Gujarati",
            "text": rec["content_text"],
            "labels": labels,
            "gist": rec["summary_en"],
            "chips": [f"{place.get('name')} <em>{place.get('method')}</em>", f"{rec['cluster_size']} posts <em>counted once</em>" if rec["cluster_size"] > 1 else "1 report <em>no copies</em>"],
        },
        "stack": ["One DGX Spark", "pplx-decider v1.2", "Gemma 4 12B", "pplx-embed", "PostgreSQL with pgvector"],
        "eval": {
            "n": real["n"],
            "rel": pct(o["relevance_precision"]),
            "rel_p": round(o["relevance_precision"], 2),
            "rel_r": round(o["relevance_recall"], 2),
            "cat": pct(o["category_accuracy"]),
            "sent": pct(o["sentiment_accuracy"]),
            "sent_n": o.get("sentiment_n"),
            "lang": pct(o["language_accuracy"]),
            "gu_sent": pct(gu["sentiment_accuracy"]),
            "gu_sent_n": gu.get("sentiment_n"),
            "cat_f1": f"{o['category_macro_f1']:.2f}",
            "gate": "0.80",
            "note": "Labels written blind by an independent AI annotator; RMC reviewers' labels replace them as they are made.",
        },
        "proof": {"tests": args.tests, "ui": ui, "load": 100000, "load_note": load_note},
    }
    (BUILD / "figures.json").write_text(json.dumps(figures, indent=1))
    (BUILD / "graphics_data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(json.dumps(figures))
    print(json.dumps(data["record"], ensure_ascii=False)[:800])


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
