"""CLI: python -m civic <command>. Commands: init | seed | ingest [source] | analyze [n] | alerts | summaries [days] | report [period] | eval | serve"""
from __future__ import annotations
import asyncio, json, logging, sys
from . import analytics, config, db, ingest, nlp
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
    elif cmd == "alerts": print(json.dumps(await analytics.run_alerts()))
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
