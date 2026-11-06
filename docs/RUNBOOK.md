# Runbook

## Dependencies (all local)
- `argus-modelhost.service` (user unit) -> deciders + embeddings on :30003. `curl :30003/decider/health` shows tier states; the 27B loads itself once ~54 GiB is free (2-4 min).
- `argus-gemma.service` (user unit) -> Gemma 4 12B on :30001. `curl :30001/v1/models`.
- `argus-sandbox-db` docker container -> Postgres on :55433, database `civic`, role `civic`.
- Memory on the GB10: model host ~65 GiB + 12B ~16 GiB; keep >= 10 GiB free (memguard line is 6 GiB).

## Start / stop
```
systemctl --user start argus-modelhost argus-gemma      # models (order does not matter; host waits for memory)
.venv/bin/python -m civic serve                          # or the unit in deploy/
```
Health: `GET /api/health` reports every model, the last ingest and the analysis backlog.

## Failure modes
- Model host down: analysis pauses (breaker, 60 s cooldown); records queue; nothing is lost. Dashboard keeps serving stored data.
- Generator down: labels still produced; gist/locations from gazetteer only; summaries say "generator offline".
- Source 403/timeout: run logged with error, `source_failure` alert raised, other sources continue.
- Postgres down: API 500s; restart the container, nothing else to repair.

## Data lifecycle
- `retention_days` setting (default 180): expired records are soft-deleted, text replaced by a stub, analyses removed; audit rows remain.
- Reviews never overwrite `analyses`; effective labels are computed at query time.
- Backups: `docker exec argus-sandbox-db pg_dump -U polyoculus civic > civic.sql`.

## Re-evaluate
`python -m civic eval` after any model/prompt change; compare `eval/REPORT.md` per language before raising thresholds.
