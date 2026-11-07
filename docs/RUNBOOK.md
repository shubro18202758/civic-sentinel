# Runbook

For whoever keeps Civic Sentinel running. Installation is in `DEPLOYMENT.md`.

## Start and stop

```bash
systemctl --user start argus-modelhost argus-gemma      # models; the host waits for memory, the 27B tier takes 2-4 minutes
scripts/start.sh                                         # API, dashboard, scheduler (detached; pid in var/api.pid)
scripts/stop.sh                                          # stops by recorded pid, never by matching a process name
.venv/bin/python -m civic status                         # sources, backlog, stale analyses, queue, alerts, topics
```

`deploy/civic-api.service` is the same thing as a user unit, for a permanent install. On this machine other people's services share the box: do not restart `gdm`, `docker` or `logind`, and never `pkill -f`.

## What runs when

| Job | When | Notes |
|---|---|---|
| Ingest | every 10 min | Sources run independently; a slow one does not hold up the others |
| Analysis | every 2 min, up to 300 records | Newest first, backfills last. Each run also fills in gists missed during a generator outage |
| Emerging topics, then alerts | every 10 min | Live data only unless an administrator opts a demo in |
| Department summaries | hourly | No model call when a department's evidence is unchanged |
| Reports | daily 06:00, Monday 06:15, 1st of the month 06:30 (local) | Stored under Reports |
| Retention purge | every 6 h | |
| Backup | daily 02:30 (local) | Newest 14 kept in `var/backups` |
| Heartbeat | every 5 min | Basis of the availability indicator |

## Where to look

- **Administration > System health** shows models, backlog, each job's last run and the raw health document. `GET /api/health` with a token gives the same.
- **Administration > Data sources > Details** shows each feed's last status, failures in a row, last success and next try.
- **Logs:** `var/api.log`, one JSON object per line, rotated at 20 MB, 5 files. Slow (over 3 s) and failed requests are logged with a request id, which also comes back in the `X-Request-ID` header. `var/api.out` catches anything before logging starts.
- **Metrics:** `GET /api/metrics` in Prometheus format: request counts and p95 by route, backlog, failures, open alerts, source age, model breakers.

## Source health states

| State | Meaning | What to do |
|---|---|---|
| `ok` | Every feed answered | Nothing |
| `partial` | Some feeds failed; the rest were ingested | Look at Details. Often a temporary rate limit |
| `error` | Every feed failed | Look at Details; a `source_failure` alert is raised |
| `cooldown` | Every feed is in back-off after failures | It retries by itself; 429 waits at least 15 minutes, 401/403/404 six hours, other errors double from 5 minutes |
| `needs_credentials` | The connector needs a key, or the public endpoint refuses this network | Set the variable shown, or disable the source |
| `empty` | Feeds answered with nothing | Normal for a quiet feed |

To retry a feed before its back-off ends, press Run after clearing its state: `DELETE FROM source_feed_state WHERE source_id='...'`.

## Failure modes

- **Model host down.** Analysis pauses (breaker, 60 s cooldown); records wait; `analysis_failures` shows them as `infrastructure`; nothing is lost. The dashboard serves stored data.
- **Generator down.** Labels continue. Gists and model-found locations wait, and are filled in automatically once it is back without changing any label. Gazetteer locations still work, summaries say so, reports use the rule-based executive summary, topic titles fall back to key phrases.
- **Embedder down.** Records wait in the queue and are analysed when it returns. They are never stored without a vector, because such a record could not be clustered or found.
- **A record keeps failing.** After 5 attempts it is set aside (`analysis_failures.given_up`) and counted against processing reliability. Fix the cause, then `DELETE FROM analysis_failures WHERE given_up`.
- **Source 403, 429 or timeout.** Handled as above; other sources continue.
- **Database down.** `/api/health` returns 503 and pages show errors. Restart the database; nothing else needs repair.
- **Heat.** The box has a history of unexplained hard power-offs (see `~/thermal-blackbox/log.csv`). Sustained analysis keeps the GPU in the low 80s C. If it climbs, lower `CIVIC_ANALYZE_CONCURRENCY`.

## Throughput

One GB10 serves the decider tiers, the embedder and the 12B together. With concurrency 4, a civic post takes about 12 s end to end (three decider requests, generator, embedding), so about 15 civic posts per minute; a non-civic post costs one flash call and an embedding. Live ingestion is far below that; a large backfill or re-analysis takes an hour or two and the dashboard stays responsive because interactive calls go ahead of the bulk queue.

## Prompt versions and re-analysis

`civic/nlp.py` carries `PROMPT_VERSION`; each analysis stores it. After changing a question or instruction: bump it, restart the API (or the scheduler keeps stamping the old version), then

```bash
.venv/bin/python -m civic reanalyze stale 2000     # or: rules | all | synthetic | <source id>
.venv/bin/python -m civic eval
```

`reanalyze rules` re-applies only the deterministic post-rules, without model calls. `recluster` rebuilds every duplicate and same-incident cluster from stored embeddings, for example after changing a threshold, without re-labelling. Reviewer decisions, including location confirmations and rejections, survive. To try a question change without touching the database, use `scripts/prompt_lab.py`: it scores the labelled set and the dev half of the real-record set, and never sees the test half.

## Backup, restore and disaster recovery

- **Take one now:** `python -m civic backup`, or Administration > Backups. Files are `var/backups/civic-<utc>.sql.gz` with a manifest of row counts, mode 600.
- **Prove it restores:** `python -m civic restore-drill`, or the button. It restores the latest backup into a throw-away database, compares row counts with the manifest and drops it. The live database is not touched. Run it monthly and after upgrades.
- **Off-site:** backups stay on this disk until copied. Copy `var/backups` to RMC-approved storage on a schedule, for example `rsync -a var/backups/ backup-host:civic/`.

**Real restore,** for example onto a new machine:

```bash
scripts/stop.sh
docker exec -i <db> psql -U <superuser> -c "CREATE DATABASE civic OWNER civic"
gunzip -c var/backups/civic-<stamp>.sql.gz | docker exec -i <db> psql -U <superuser> -d civic -v ON_ERROR_STOP=1
scripts/start.sh
curl -s http://127.0.0.1:8900/api/health
```

Then verify the audit chain (Administration > Audit log > Verify chain) and open the dashboard. Recovery point: the last nightly backup, so up to 24 hours; ingested public data refills itself from the feeds, while reviews and annotations since the backup would be lost. Recovery time: about the drill's duration plus the 2-4 minutes the models need to load. `var/jwt.secret` is not in the database: without it users simply sign in again.

## Tests

```bash
.venv/bin/python -m pytest -q tests                 # unit and integration, needs the civic_test database, no GPU
PYTHONPATH=. .venv/bin/python scripts/smoke_live.py  # contract check against the real model services
PYTHONPATH=. .venv/bin/python scripts/serve_ui_test.py 8901 &   # isolated dashboard for browser tests
python scripts/ui_check.py --base http://127.0.0.1:8901 --axe axe.min.js   # needs playwright and axe-core
scripts/docker_smoke.sh                                                     # the image, end to end, on a temporary database
PYTHONPATH=. .venv/bin/python scripts/loadtest.py    # section 11 workload in a separate database -> eval/NFR.md
PYTHONPATH=. .venv/bin/python scripts/benchmark.py   # candidate models on the labelled sets -> eval/BENCHMARK.md
PYTHONPATH=. .venv/bin/python scripts/gen_docs.py    # regenerates docs/API.md, docs/SCHEMA.md, docs/openapi.json
PYTHONPATH=. .venv/bin/python scripts/pilot_report.py # regenerates docs/PILOT_REPORT.md
```

Create the test database once: `CREATE DATABASE civic_test OWNER civic`, then `CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;` inside it as a superuser.

## Adding things without code

- **A feed:** Administration > Add a feed source. Any RSS/Atom URL, with an optional language hint and keep-only pattern. Other connector types go through `POST /api/sources`.
- **A department, category or issue type:** Administration > Taxonomy. A department change applies at once; a new category or issue type makes existing analyses stale.
- **Ward boundaries:** Administration > Maps and demo data. GeoJSON with a ward number in each feature's properties.
- **A complaint export:** enable `rmc-export` and drop CSV or JSONL files into `var/imports`, or upload one by hand. A `location` or `ward` column becomes source metadata.
