"""Command line: python -m civic <command>

Pipeline    init | seed | ingest [source] | backfill [months] | analyze [n] | reanalyze [stale|rules|all|synthetic|<source>] [n] | recluster | alerts | emerging | summaries [days] | report [daily|weekly|monthly] [--data all]
Evaluation  eval | load-silver
Operations  serve | status | kpis | backup | restore-drill | purge | create-admin <username>
"""

from __future__ import annotations

import asyncio
import getpass
import json
import logging
import sys

from . import analytics, auth, config, db, emerging, evaluation, ingest, metrics, nlp, ops, reports, scope, taxonomy
from .logging_setup import configure as configure_logging


async def prepare() -> None:
    await db.init_schema()
    await taxonomy.refresh(force=True)
    await ingest.ensure_sources()
    await analytics.ensure_rules()
    await auth.ensure_demo_users()
    await auth.retire_demo_accounts()


async def main(argv: list[str]) -> None:
    cmd = argv[0]
    await prepare()
    if cmd == "init":
        print("schema, sources, rules, users ready")
    elif cmd == "seed":
        print("gazetteer:", await ingest.load_gazetteer())
        print(json.dumps({k: v for k, v in (await ingest.run_source("synthetic-demo")).items() if k != "feeds"}))
    elif cmd == "ingest":
        out = await ingest.run_source(argv[1]) if len(argv) > 1 else await ingest.run_all()
        print(json.dumps(out, indent=1, default=str, ensure_ascii=False))
    elif cmd == "backfill":
        print(json.dumps(await ingest.backfill_news(int(argv[1]) if len(argv) > 1 else 6), ensure_ascii=False))
    elif cmd == "analyze":
        n = int(argv[1]) if len(argv) > 1 else 300
        total = 0
        while True:
            d = await nlp.analyze_pending(min(n - total, 100))
            total += d
            print("analysed", total, flush=True)
            if d == 0 or total >= n:
                break
    elif cmd == "reanalyze":
        target = argv[1] if len(argv) > 1 else "stale"
        n = int(argv[2]) if len(argv) > 2 else 500
        if target == "rules":
            print("rules re-applied to", await nlp.reapply_rules(n))
        else:
            total = last = 0
            while total < n:
                d, last = await nlp.reanalyze(target, min(n - total, 100), last)
                total += d
                print("re-analysed", total, flush=True)
                if d == 0:
                    break
    elif cmd == "recluster":
        print(json.dumps(await nlp.recluster()))
    elif cmd in ("alerts", "emerging", "summaries"):
        with scope.using(await scope.job_scope()):
            if cmd == "emerging":
                print(json.dumps(await emerging.compute_emerging(), default=str))
            elif cmd == "alerts":
                print(json.dumps(await analytics.run_alerts()))
            else:
                print("summaries regenerated:", await analytics.refresh_summaries(int(argv[1]) if len(argv) > 1 else 7))
    elif cmd == "status":
        for r in await db.fetch(
            "SELECT s.id, s.enabled, s.last_status, s.last_count, s.last_run, (SELECT count(*) FROM records r WHERE r.source_id=s.id AND r.deleted_at IS NULL) AS records FROM sources s ORDER BY id"
        ):
            print(f"{r['id']:18s} enabled={r['enabled']!s:5s} last={r['last_status'] or '-':18s} +{r['last_count'] or 0:<4d} records={r['records']:<5d} {r['last_run'] or ''}")
        print(
            "pending analysis:",
            await db.fetchval("SELECT count(*) FROM records r LEFT JOIN analyses a ON a.record_id=r.id WHERE a.record_id IS NULL AND r.deleted_at IS NULL"),
            "| stale prompt:",
            await db.fetchval("SELECT count(*) FROM analyses WHERE model_versions->>'prompt' IS DISTINCT FROM $1", nlp.prompt_version()),
            "| failures:",
            await db.fetchval("SELECT count(*) FROM analysis_failures"),
            "| needs verification:",
            await db.fetchval("SELECT count(*) FROM record_review_state WHERE review_status='needs_verification'"),
            "| open alerts:",
            await db.fetchval("SELECT count(*) FROM alerts WHERE status='open'"),
            "| emerging:",
            await db.fetchval("SELECT count(*) FROM emerging_topics WHERE status='active'"),
        )
    elif cmd == "report":
        data = "all" if "--data" in argv and argv[argv.index("--data") + 1] == "all" else "live"
        positional = [a for a in argv[1:] if a not in ("--data", "all")]
        with scope.using(scope.Scope(data=data)):
            r = await reports.generate_report(positional[0] if positional else "weekly", actor="cli")
        print(r["markdown"][:2000])
    elif cmd == "eval":
        print(json.dumps(await evaluation.run_eval(), indent=1, ensure_ascii=False)[:4000])
    elif cmd == "load-silver":
        print("silver labels attached:", await evaluation.load_silver())
    elif cmd == "kpis":
        print(json.dumps(await metrics.kpis(), indent=1, default=str, ensure_ascii=False))
    elif cmd == "backup":
        print(json.dumps(await ops.run_backup(), indent=1))
    elif cmd == "restore-drill":
        print(json.dumps(await ops.restore_drill(argv[1] if len(argv) > 1 else None), indent=1))
    elif cmd == "purge":
        print("purged:", await ingest.purge_expired())
    elif cmd == "create-admin":
        username = argv[1]
        password = getpass.getpass("New administrator password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        if problem := auth.password_problem(password, username):
            print(problem)
            sys.exit(2)
        await db.execute(
            "INSERT INTO users(username,password_hash,role) VALUES ($1,$2,'admin') ON CONFLICT (username) DO UPDATE SET password_hash=EXCLUDED.password_hash, role='admin', disabled=FALSE, password_changed_at=now()",
            username,
            auth.hash_password(password),
        )
        await db.audit("cli", "user.create_admin", username)
        print("administrator ready:", username)
    else:
        print(__doc__)
    await db.close()


if __name__ == "__main__":
    args = sys.argv[1:] or ["serve"]
    if args[0] == "serve":
        import uvicorn

        uvicorn.run("civic.api:app", host=config.API_HOST, port=config.API_PORT, log_level="info", access_log=False, forwarded_allow_ips=config.TRUSTED_PROXIES)
    else:
        configure_logging(to_file=False)
        logging.getLogger().setLevel(logging.WARNING if args[0] in ("status", "kpis") else logging.INFO)
        asyncio.run(main(args))
