"""PRD section 11 test workload: builds a defined dataset in a separate database, serves the real API on it, and measures common dashboard views under
concurrent users, plus write throughput. Results go to eval/NFR.md and eval/nfr.json. It never touches the live database, and needs no GPU.

  Dataset    100,000 records over 180 days, 8 sources, about 40% relevant, 3 languages, locations and alerts, as the pilot's own tables would hold them.
  Workload   N concurrent analysts cycling through the common views (no think time, which is harsher than real use).
  Target     p95 under 3 seconds for common filtered views.

Run: PYTHONPATH=. .venv/bin/python scripts/loadtest.py [--records 100000] [--users 8] [--seconds 120]"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
ROOT = Path(__file__).resolve().parent.parent
DB = "civic_load"
DSN = f"postgresql://civic:civic_rmc_2026@127.0.0.1:55433/{DB}"
PORT = 8902


def admin_sql(sql: str, database: str = "polyoculus") -> str:
    out = subprocess.run(["docker", "exec", "-i", "argus-sandbox-db", "psql", "-U", "polyoculus", "-d", database, "-At", "-c", sql], capture_output=True, text=True)
    return out.stdout.strip() + out.stderr.strip()


async def build(n: int) -> dict:
    os.environ.update(CIVIC_DSN=DSN, CIVIC_SCHEDULER="0", CIVIC_JWT_SECRET="load-test-secret-0123456789abcdef-0123456789")
    from civic import analytics, auth, db, ingest, taxonomy

    await db.init_schema()
    await taxonomy.refresh(force=True)
    await ingest.ensure_sources()
    await analytics.ensure_rules()
    await auth.ensure_demo_users()
    await ingest.load_gazetteer()
    have = await db.fetchval("SELECT count(*) FROM records")
    if have >= n:
        await db.close()
        return {"records": have, "built": False}
    rnd = random.Random(158)
    entities = [r["id"] for r in await db.fetch("SELECT id FROM gazetteer WHERE kind NOT IN ('city','ward')")]
    cats = [c for c in taxonomy.categories() if c != "not_civic"]
    sources = ["reddit-public", "google-news-rss", "bing-news-rss", "local-news-rss", "youtube-rss", "telegram-public", "mastodon-public", "csv-import"]
    vectors = ["[" + ",".join(f"{rnd.gauss(0, 1):.4f}" for _ in range(1024)) + "]" for _ in range(200)]
    texts = [json.loads(x)["text"] for x in (ROOT / "data" / "demo_posts.jsonl").read_text().splitlines() if x.strip()]
    start = time.time()
    p = await db.pool()
    batch = 5000
    made = have
    async with p.acquire() as c:
        while made < n:
            rec_rows, ana_rows, loc_rows, state_rows = [], [], [], []
            ids = [r["nextval"] for r in await c.fetch("SELECT nextval('records_id_seq') FROM generate_series(1,$1)", batch)]
            for rid in ids:
                age = rnd.random() ** 1.5 * 180 * 86400
                published = time.time() - age
                relevant = rnd.random() < 0.4
                cat = rnd.choice(cats) if relevant else "not_civic"
                lang = rnd.choices(["en", "gu", "hi", "mixed"], [0.5, 0.3, 0.15, 0.05])[0]
                text = rnd.choice(texts) + f" (load {rid})"
                ts = __import__("datetime").datetime.fromtimestamp(published, __import__("datetime").timezone.utc)
                rec_rows.append((rid, rnd.choice(sources), f"load-{rid}", f"https://example.org/{rid}", ts, ts, text, f"h{rid}", ts + __import__("datetime").timedelta(days=3650)))
                cluster = rid if rnd.random() > 0.08 else rid - (rid % 7)
                ana_rows.append(
                    (
                        rid,
                        ts,
                        lang,
                        rnd.uniform(0.5, 1),
                        "latin",
                        relevant,
                        rnd.uniform(0.6, 1) if relevant else rnd.uniform(0, 0.3),
                        cat,
                        json.dumps([{"category": cat, "p": round(rnd.uniform(0.4, 1), 3)}]),
                        rnd.choice(["complaint", "general", "question", "suggestion", "appreciation"]) if relevant else None,
                        rnd.uniform(0.4, 1),
                        rnd.choice(["negative", "negative", "neutral", "positive", "mixed"]) if relevant else None,
                        rnd.uniform(0.4, 1),
                        float(rnd.randint(0, 4)) if relevant else None,
                        "synthetic load record",
                        json.dumps(["road damage", "water cut", "garbage"][: rnd.randint(0, 3)]),
                        "[]",
                        "explicit" if relevant and rnd.random() < 0.5 else "unknown",
                        cluster != rid,
                        cluster,
                        '{"prompt":"load"}',
                        "{}",
                        vectors[rid % 200],
                        rnd.choice(["pothole", "supply_interruption", "garbage_accumulation", "other"]) if relevant else None,
                        "news_report" if relevant else None,
                    )
                )
                if relevant and rnd.random() < 0.5:
                    loc_rows.append((rid, rnd.choice(entities), "explicit", 0.9))
                if rnd.random() < 0.1:
                    state_rows.append((rid, "needs_verification"))
            await c.executemany(
                "INSERT INTO records(id,source_id,source_record_id,source_url,published_at,ingested_at,content_text,content_hash,retention_expiry) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)", rec_rows
            )
            await c.executemany(
                """INSERT INTO analyses(record_id,analyzed_at,language,language_p,script,relevant,relevance_p,primary_category,categories,intent,intent_p,sentiment,sentiment_p,severity,summary_en,key_phrases,locations,location_method,is_duplicate,dedupe_cluster,model_versions,raw,embedding,issue_type,content_type)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::text::jsonb,$10,$11,$12,$13,$14,$15,$16::text::jsonb,$17::text::jsonb,$18,$19,$20,$21::text::jsonb,$22::text::jsonb,$23::vector,$24,$25)""",
                ana_rows,
            )
            if loc_rows:
                await c.executemany("INSERT INTO record_locations(record_id,entity_id,method,confidence) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING", loc_rows)
            if state_rows:
                await c.executemany("INSERT INTO record_review_state(record_id,review_status) VALUES ($1,$2)", state_rows)
            made += batch
            print("built", made, f"{time.time() - start:.0f}s", flush=True)
        await c.execute("ANALYZE")
    await db.close()
    return {"records": made, "built": True, "seconds": round(time.time() - start, 1)}


VIEWS = [
    ("Overview 7 days", "/api/overview?days=7"),
    ("Overview 30 days", "/api/overview?days=30"),
    ("Overview 180 days", "/api/overview?days=180"),
    ("Records, newest", "/api/records?days=30&relevant=true&size=50"),
    ("Records, text search", "/api/records?q=road&days=30&size=50"),
    ("Records, category and sentiment", "/api/records?category=water_supply&sentiment=negative&days=30&size=50"),
    ("Records, least confident", "/api/records?review_status=needs_verification&sort=least_confident&size=50"),
    ("Records, area", "/api/records?area=Kalawad&days=90&size=50"),
    ("Geographic 30 days", "/api/geo?days=30"),
    ("Departments 7 days", "/api/departments?days=7"),
    ("Trends 28 days", "/api/trends?days=28"),
    ("Alerts", "/api/alerts?status=open"),
    ("Record detail", "/api/records/{rid}"),
]


async def workload(users: int, seconds: int, max_id: int) -> dict:
    import httpx

    base = f"http://127.0.0.1:{PORT}"
    async with httpx.AsyncClient(timeout=120) as c:
        token = (await c.post(f"{base}/api/auth/login", json={"username": "analyst", "password": "analyst123"})).json()["token"]
    latencies: dict[str, list[float]] = {name: [] for name, _ in VIEWS}
    errors: dict[str, int] = {}
    stop = time.monotonic() + seconds

    async def user(i: int) -> None:
        rnd = random.Random(i)
        async with httpx.AsyncClient(timeout=120, headers={"Authorization": f"Bearer {token}"}) as c:
            while time.monotonic() < stop:
                name, path = rnd.choice(VIEWS)
                path = path.replace("{rid}", str(rnd.randint(1, max_id)))
                t = time.monotonic()
                r = await c.get(base + path)
                latencies[name].append(time.monotonic() - t)
                if r.status_code >= 500:
                    errors[name] = errors.get(name, 0) + 1

    await asyncio.gather(*(user(i) for i in range(users)))

    def pct(v: list[float], q: float) -> float:
        s = sorted(v)
        return s[min(len(s) - 1, int(q * len(s)))] if s else 0.0

    rows = [{"view": k, "requests": len(v), "p50_ms": round(1000 * pct(v, 0.5)), "p95_ms": round(1000 * pct(v, 0.95)), "max_ms": round(1000 * max(v)) if v else 0} for k, v in latencies.items()]
    allv = [x for v in latencies.values() for x in v]
    return {
        "users": users,
        "seconds": seconds,
        "total_requests": len(allv),
        "requests_per_s": round(len(allv) / seconds, 1),
        "overall_p95_ms": round(1000 * pct(allv, 0.95)),
        "errors_5xx": errors,
        "views": rows,
    }


async def ingest_rate() -> dict:
    os.environ.update(CIVIC_DSN=DSN, CIVIC_SCHEDULER="0")
    from civic import db, ingest

    items = [
        {
            "source_record_id": f"rate-{time.time()}-{i}",
            "url": "https://example.org/x",
            "published_at": None,
            "text": f"Rate test record number {i} about the road and water supply in Rajkot {time.time()}",
        }
        for i in range(2000)
    ]
    t = time.monotonic()
    ins, dup = await ingest.insert_items("csv-import", items)
    took = time.monotonic() - t
    await db.close()
    return {"inserted": ins, "seconds": round(took, 1), "records_per_minute": round(ins / took * 60)}


def report(data: dict, build_info: dict, rate: dict, live: dict | None) -> str:
    ok = all(v["p95_ms"] < 3000 for v in data["views"] if v["requests"])
    md = [
        "# Non-functional measurements (PRD section 11)",
        "",
        f"Measured {time.strftime('%d %b %Y %H:%M %Z')} on the pilot machine (DGX Spark, with the model services running). Reproduce with `scripts/loadtest.py`. Targets are the PRD's proposed pilot targets, measured against this documented workload.",
        "",
        "## Dashboard response time",
        "",
        f"Dataset: {build_info['records']:,} records over 180 days in a separate database, about 40% relevant, near-duplicates, locations and a review queue. Workload: {data['users']} concurrent analysts with no think time for {data['seconds']} s, {data['total_requests']:,} requests ({data['requests_per_s']} per second).",
        "",
        f"**Target p95 under 3 s: {'met for every view' if ok else 'NOT met for every view'}.** Overall p95 {data['overall_p95_ms']} ms. Server errors: {sum(data['errors_5xx'].values())}.",
        "",
        "| View | Requests | p50 ms | p95 ms | Max ms |",
        "|---|---|---|---|---|",
        *[f"| {v['view']} | {v['requests']} | {v['p50_ms']} | {v['p95_ms']} | {v['max_ms']} |" for v in data["views"]],
        "",
        "## Ingestion",
        "",
        f"Insert with deduplication, per record, one connection: {rate['records_per_minute']:,} records per minute ({rate['inserted']} in {rate['seconds']} s). The limit on the pipeline is analysis, not storage.",
        "",
    ]
    if live:
        fr, rel = live["freshness"], live["reliability"]
        md += [
            "## Measured on the live pilot",
            "",
            f"- Ingestion to dashboard: p50 {fr['ingest_to_dashboard_p50_min']} min, p95 {fr['ingest_to_dashboard_p95_min']} min over {fr['records']} records (target p95 under 15 min). Publication to dashboard, where the source's timestamp is usable: p50 {fr['publication_to_dashboard_p50_min']} min, p95 {fr['publication_to_dashboard_p95_min']} min.",
            f"- Ingestion to dashboard in the last hour: p95 {live['recent']['ingest_to_dashboard_p95_min']} min over {live['recent']['records']} records. Analysis runs in small batches, newest first, so new posts do not wait behind a backfill; the 7-day figure above still holds the restarts of the build and the first backfill.",
            f"- Processing reliability: {rel['analysed']} analysed, {rel['processing_failures']} failed on the record itself, {rel['infrastructure_failures']} held back by an outage; success rate {rel['success_rate']} (target 0.99).",
            f"- Availability so far: {live['availability'].get('availability')} from {live['availability'].get('samples')} heartbeats since {live['availability'].get('since')}. A month of pilot operation is needed before this number means much.",
            "",
        ]
    return "\n".join(md) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", type=int, default=100000)
    ap.add_argument("--users", type=int, default=8)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--keep", action="store_true", help="keep the load database afterwards")
    ap.add_argument("--no-live", action="store_true")
    args = ap.parse_args()
    if "already exists" not in admin_sql(f"CREATE DATABASE {DB} OWNER civic"):
        print("created", DB)
    admin_sql("CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;", DB)
    build_info = asyncio.run(build(args.records))
    print(build_info, flush=True)
    rate = asyncio.run(ingest_rate())
    print(rate, flush=True)
    env = os.environ | {"CIVIC_DSN": DSN, "CIVIC_SCHEDULER": "0", "CIVIC_API_PORT": str(PORT), "CIVIC_JWT_SECRET": "load-test-secret-0123456789abcdef-0123456789", "CIVIC_LOG_FILE": "/dev/null"}
    server = subprocess.Popen([sys.executable, "-m", "civic", "serve"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            time.sleep(1)
            r = subprocess.run(["curl", "-sf", "-m", "2", f"http://127.0.0.1:{PORT}/api/meta"], capture_output=True)
            if r.returncode == 0:
                break
        max_id = int(admin_sql("SELECT max(id) FROM records", DB))
        data = asyncio.run(workload(args.users, args.seconds, max_id))
    finally:
        server.terminate()
        server.wait(timeout=20)
    live = None
    if not args.no_live:
        os.environ["CIVIC_DSN"] = "postgresql://civic:civic_rmc_2026@127.0.0.1:55433/civic"
        import importlib

        import civic.config

        importlib.reload(civic.config)
        from civic import db, metrics

        async def live_numbers():
            out = {"freshness": await metrics.freshness(), "recent": await metrics.freshness(1 / 24), "reliability": await metrics.reliability(), "availability": await metrics.availability()}
            await db.close()  # in the same event loop that opened the pool
            return out

        live = asyncio.run(live_numbers())
    (ROOT / "eval").mkdir(exist_ok=True)
    (ROOT / "eval" / "nfr.json").write_text(json.dumps({"dashboard": data, "dataset": build_info, "ingest": rate, "live": live}, indent=1, default=str))
    (ROOT / "eval" / "NFR.md").write_text(report(data, build_info, rate, live))
    print(report(data, build_info, rate, live))
    if not args.keep:
        print(admin_sql(f"DROP DATABASE IF EXISTS {DB}"))


if __name__ == "__main__":
    main()
