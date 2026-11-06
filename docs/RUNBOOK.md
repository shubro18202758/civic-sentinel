# Runbook

## Dependencies (all local)
- `argus-modelhost.service` (user unit) -> deciders + embeddings on :30003. `curl :30003/decider/health` shows tier states; the 27B loads itself once ~54 GiB is free (2-4 min).
- `argus-gemma.service` (user unit) -> Gemma 4 12B on :30001. `curl :30001/v1/models`.
- `argus-sandbox-db` docker container -> Postgres on :55433, database `civic`, role `civic`.
- Memory on the GB10: model host ~65 GiB + 12B ~16 GiB; keep >= 10 GiB free (memguard line is 6 GiB).

## Start / stop
```
systemctl --user start argus-modelhost argus-gemma      # models (order does not matter; host waits for memory)
scripts/start.sh                                         # API + dashboard + scheduler, detached (setsid), pid in var/api.pid, log var/api.log
scripts/stop.sh                                          # stops by pid (never by process-name pattern)
```
`deploy/civic-api.service` is the equivalent user unit for a permanent install. Health: `GET /api/health` reports every
model, the prompt version, how many analyses are stale against it, the last ingest, the backlog and the running jobs.

## Throughput
One GB10 serves the 27B full tier, the 4.5B flash tier, the embedder and the 12B generator together. Measured on
7 Nov 2026 with two analysis workers (API scheduler + CLI) at concurrency 4 each: ~12-15 relevant records/min; non-civic
posts cost one flash call (~0.1 s). A 1,000-record backlog therefore clears in roughly an hour; the dashboard stays
responsive because interactive calls carry `X-Decider-Priority: interactive` and bypass the bulk queue.

## Prompt versions and re-analysis
`civic/nlp.py` carries `PROMPT_VERSION`. Every analysis stores it in `model_versions.prompt`. After changing a question,
instruction or rule: bump the version, restart the API, then
```
.venv/bin/python -m civic reanalyze stale 500      # or: synthetic | all | <source id>
.venv/bin/python -m civic eval                     # per-language table -> eval/REPORT.md
```
Administration > "Re-analyse stale" does the same in the background. Reviewer decisions survive re-analysis (only
`pending` / `needs_verification` states are recomputed).

## Failure modes
- Model host down: analysis pauses (breaker, 60 s cooldown); records queue; nothing is lost. Dashboard keeps serving stored data.
- Generator down: labels still produced; gist/locations from gazetteer only; summaries say "generator offline"; emerging topics fall back to key-phrase titles.
- Source 403/429/timeout: run logged with the error, `source_failure` alert raised, other sources continue. Reddit's public feeds rate-limit per IP: the connector honours `Retry-After` once and waits 6 s between feeds.
- Postgres down: API 500s; restart the container, nothing else to repair.

## Data lifecycle
- `retention_days` setting (default 180): expired records are soft-deleted, text replaced by a stub, analyses removed; audit rows remain.
- Reviews never overwrite `analyses`; effective labels are computed at query time.
- Backups: `docker exec argus-sandbox-db pg_dump -U polyoculus civic > civic.sql`.

## Adding a source without code
Administration > "Add a feed source": any RSS/Atom URL list with an optional language hint and a keep-only regex
(state-wide feeds are filtered to Rajkot items before storage). Other connector types (`gnews`, `bing-news`, `telegram`,
`mastodon`, `bluesky`) are configured through `PUT /api/sources/{id}` with their `config` documented in `civic/ingest.py`.

## Status at a glance
`.venv/bin/python -m civic status` prints every source's last run and record count, the analysis backlog, stale analyses,
the verification queue, open alerts and active emerging topics.
