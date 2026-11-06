"""CLI: python -m civic <command>. Commands: init | seed | ingest [source] | analyze [n] | reanalyze [stale|rules|all|synthetic|<source>] [n] | alerts | emerging | summaries [days] | report [period] | eval | status | serve"""
from __future__ import annotations
import asyncio, json, logging, sys
from . import analytics, config, db, emerging, ingest, nlp
from .auth import ensure_demo_users

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

async def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "serve"
    if cmd == "serve":
        import uvicorn; uvicorn.run("civic.api:app", host=config.API_HOST, port=config.API_PORT, log_level="info"); return
    await db.init_schema(); await ingest.ensure_sources(); await analytics.ensure_rules(); await ensure_demo_users()
    if cmd == "init": print("schema, sources, rules, users ready")
    elif cmd == "seed": print("gazetteer:", await ingest.load_gazetteer()); print(json.dumps(await ingest.run_source("synthetic-demo")))
    elif cmd == "ingest":
        print(json.dumps(await (ingest.run_source(argv[1]) if len(argv) > 1 else ingest.run_all()), indent=1, default=str))
    elif cmd == "analyze":
        n = int(argv[1]) if len(argv) > 1 else 300; total = 0
        while True:
            d = await nlp.analyze_pending(min(n - total, 100)); total += d; print("analysed", total, flush=True)
            if d == 0 or total >= n: break
    elif cmd == "reanalyze":
        scope = argv[1] if len(argv) > 1 else "stale"; n = int(argv[2]) if len(argv) > 2 else 500; total = 0; last = 0
        if scope == "rules": print("rules re-applied to", await nlp.reapply_rules(n)); await db.close(); return
        while total < n:
            d, last = await nlp.reanalyze(scope, min(n - total, 100), last); total += d; print("re-analysed", total, flush=True)
            if d == 0: break
    elif cmd == "alerts": print(json.dumps(await analytics.run_alerts()))
    elif cmd == "emerging": print(json.dumps(await emerging.compute_emerging(), default=str))
    elif cmd == "status":
        for r in await db.fetch("""SELECT s.id, s.enabled, s.last_status, s.last_count, s.last_run, (SELECT count(*) FROM records r WHERE r.source_id=s.id AND r.deleted_at IS NULL) AS records FROM sources s ORDER BY id"""):
            print(f"{r['id']:18s} enabled={r['enabled']!s:5s} last={r['last_status'] or '-':6s} +{r['last_count'] or 0:<4d} records={r['records']:<5d} {r['last_run'] or ''}")
        print("pending analysis:", await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL"),
              "| stale prompt:", await db.fetchval("SELECT count(*) FROM analyses WHERE model_versions->>'prompt' IS DISTINCT FROM $1", nlp.PROMPT_VERSION),
              "| needs verification:", await db.fetchval("SELECT count(*) FROM record_review_state WHERE review_status='needs_verification'"),
              "| open alerts:", await db.fetchval("SELECT count(*) FROM alerts WHERE status='open'"), "| emerging:", await db.fetchval("SELECT count(*) FROM emerging_topics WHERE status='active'"))
    elif cmd == "summaries": print("summaries:", await analytics.refresh_summaries(int(argv[1]) if len(argv) > 1 else 7))
    elif cmd == "report": r = await analytics.generate_report(argv[1] if len(argv) > 1 else "weekly"); print(r["markdown"][:1500])
    elif cmd == "eval":
        from scripts.eval import run_eval; print(json.dumps(await run_eval(), indent=1))
    else: print(__doc__)
    await db.close()

if __name__ == "__main__":
    if (sys.argv[1:] or ["serve"])[0] == "serve":
        import uvicorn; uvicorn.run("civic.api:app", host=config.API_HOST, port=config.API_PORT, log_level="info")
    else:
        asyncio.run(main(sys.argv[1:]))
