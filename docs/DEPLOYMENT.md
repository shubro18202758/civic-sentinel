# Deployment and configuration guide

Written for the RMC IT team or an integrator standing up Civic Sentinel. Day-to-day operation is in `RUNBOOK.md`.

## What has to run

| Part | What it is | Notes |
|---|---|---|
| Application | FastAPI service with its scheduler and the dashboard (`python -m civic serve`, port 8900) | Stateless apart from `var/` (JWT secret if generated, logs, backups) |
| Database | PostgreSQL 16 with the `vector` and `pg_trgm` extensions | Schema and upgrades apply themselves at start |
| Decider and embeddings | pplx-decider v1.2 (27B and 4.5B tiers) and pplx-embed-v1 behind the ARGUS model host | About 65 GiB of GPU memory |
| Generator | Gemma 4 12B on SGLang with JSON-schema support | About 16 GiB of GPU memory |
| Reverse proxy | Anything that terminates TLS | Needed for any access beyond the machine itself |

If the model services are down the dashboard keeps serving stored data and records wait in the queue. If only the generator is down, labels continue; gists come back when it returns.

## Option 1: the single-machine pilot (how this repository runs today)

```bash
cd ~/civic-sentinel
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
systemctl --user start argus-modelhost argus-gemma     # the model services
.venv/bin/python -m civic init                         # schema, sources, rules, demo users
.venv/bin/python -m civic seed                         # gazetteer and the labelled demonstration set
scripts/start.sh                                       # detached, pid in var/api.pid; scripts/stop.sh stops it
```

To survive a reboot, install the user unit. It also starts the two model units it depends on:

```bash
ln -s ~/civic-sentinel/deploy/civic-api.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now civic-api
```

## Option 2: containers with TLS

`Dockerfile` builds the application; `docker-compose.yml` adds a dedicated pgvector database and a Caddy reverse proxy that obtains a certificate. The model services need a GPU and run outside this stack.

```bash
cp .env.example .env && chmod 600 .env                 # then fill it in
docker compose up -d --build
docker compose exec api python -m civic create-admin rmc.admin     # prompts for a password
docker compose exec api python -m civic seed                       # gazetteer; adds the labelled demo set too, kept out of live figures
```

`scripts/docker_smoke.sh` builds the image and checks it on the pilot machine (arm64): sign-in, an upload analysed by the real models, a report rendered to PDF with Gujarati text, and a backup taken with the bundled client. The full compose stack, including Caddy's certificate, needs a real domain and has not been exercised on one.

## Going to production

`CIVIC_ENV=production` refuses to start while any of these holds: the development database password, demo users on, no `CIVIC_JWT_SECRET`, or binding beyond loopback without `CIVIC_TLS_TERMINATED=1`.

Before real use:

1. **Secrets.** Keep `.env` at mode 600 or inject the values from RMC's secret manager. Source credentials live only there, never in the database.
2. **Accounts.** `python -m civic create-admin <name>`, then create people in Administration. Each chooses their own password at first sign-in.
3. **TLS and network.** Only the proxy listens on the network. Bind the database and model services to internal addresses.
4. **Encryption at rest.** Put the database volume and `var/backups` on encrypted storage (LUKS or the platform's equivalent). The application hashes passwords with PBKDF2 and stores no source credentials, but the database itself holds public text and analyst notes in the clear.
5. **Backups.** Nightly backups are written to `var/backups` on the same disk. Copy them off the machine and run a restore drill (`RUNBOOK.md`).
6. **Map tiles.** The default base map is OpenStreetMap's public tile server, which sees the viewer's IP address and the map area. For a restricted deployment set `CIVIC_TILE_URL` to an approved provider, or to empty for no base map; the circles, polygons and lists still work.
7. **Demo data.** Do not run `civic seed` with the demo set in production if RMC prefers it absent; delete it with `POST /api/admin/deletions` (`kind: source`, `reference: synthetic-demo`, `confirm: synthetic-demo`, and a `reason`). It never enters live figures either way.
8. **Sign-offs.** Security test, DPDP review, retention period: see `SECURITY.md` and `PRIVACY.md`.

## What leaves the deployment boundary

| Destination | What is sent | When |
|---|---|---|
| Configured sources (Google News, Bing News, Reddit, newsroom feeds, YouTube, Telegram, Mastodon, Bluesky, and any added) | HTTP GET with a descriptive User-Agent and search terms about Rajkot; credentials only for a credentialed connector | Every 10 minutes |
| Map tile server | Viewer's IP address, map area | When a user opens the map, unless tiles are disabled |
| Webhook or mail server | Alert title, condition and confidence, plus a link in email when `CIVIC_PUBLIC_URL` is set; never source text | Only if configured |

Nothing else leaves: model calls stay on the configured internal addresses, and the dashboard's scripts, styles and libraries are served locally.

## Configuration reference

All settings are environment variables, or lines in a git-ignored `.env` beside the code.

| Variable | Default | Meaning |
|---|---|---|
| `POSTGRES_PASSWORD`, `CIVIC_DOMAIN` | required by `docker-compose.yml` | Database password and the domain Caddy gets a certificate for, in the container stack only |
| `CIVIC_ENV` | `pilot` | `production` enables the start-up refusals above and turns off demo users and public API docs |
| `CIVIC_DSN` | development DSN | PostgreSQL connection string |
| `CIVIC_API_HOST`, `CIVIC_API_PORT` | `127.0.0.1`, `8900` | Listen address |
| `CIVIC_JWT_SECRET` | generated into `var/jwt.secret` | Session signing key; required in production |
| `CIVIC_JWT_TTL_S` | `43200` | Session length in seconds |
| `CIVIC_TLS_TERMINATED` | empty | Set to `1` behind a TLS proxy; adds HSTS and allows binding beyond loopback |
| `CIVIC_TRUSTED_PROXIES` | `127.0.0.1` | Addresses whose `X-Forwarded-For` is believed, so sign-in throttling sees real clients. The container stack sets `*` because only the proxy can reach the API there |
| `CIVIC_PUBLIC_URL` | empty | Used for links in notifications |
| `CIVIC_DEMO_USERS` | `1` (`0` in production) | Creates the demo accounts and shows them on the sign-in page |
| `CIVIC_PUBLIC_DOCS` | `1` (`0` in production) | Serves interactive API docs at `/api/docs` |
| `CIVIC_DECIDER_URL`, `CIVIC_EMBED_URL` | `http://127.0.0.1:30003` | Model host |
| `CIVIC_GENERATOR_URL`, `CIVIC_GENERATOR_MODEL` | `http://127.0.0.1:30001`, `osint-argus-gemma4` | Generator |
| `CIVIC_DECIDER_SCREEN_TIER`, `CIVIC_DECIDER_LABEL_TIER` | `flash`, `full` | Decider tiers |
| `CIVIC_ANALYZE_CONCURRENCY` | `4` | Records analysed at once |
| `CIVIC_NEAR_DUP_COSINE` | `0.88` | Near-duplicate threshold (calibrated on pplx-embed-v1) |
| `CIVIC_INCIDENT_MIN_COS`, `CIVIC_INCIDENT_MIN_P` | `0.50`, `0.85` | Same-incident check: closest cosine worth asking about, and the probability that joins two reports |
| `CIVIC_NOVELTY_COS`, `CIVIC_CLUSTER_COS` | `0.62`, `0.62` | New-topic thresholds |
| `CIVIC_SCHEDULER` | `1` | Runs background jobs inside the API process |
| `CIVIC_INGEST_EVERY_MIN`, `CIVIC_ANALYZE_EVERY_MIN`, `CIVIC_TRENDS_EVERY_MIN`, `CIVIC_SUMMARY_EVERY_MIN` | `10`, `2`, `10`, `60` | Job intervals |
| `CIVIC_TIMEZONE`, `CIVIC_REPORT_DAILY_HOUR` | `Asia/Kolkata`, `6` | Scheduled reports: daily at this hour, weekly on Monday, monthly on the 1st |
| `CIVIC_RETENTION_DAYS` | `180` | Starting default retention; afterwards set in Administration |
| `CIVIC_USER_AGENT` | descriptive | Sent to every source; never impersonates a browser |
| `CIVIC_ALLOW_PRIVATE_FEEDS` | `0` | Lets added feeds and the alert webhook point at private addresses, for a service on RMC's own network |
| `CIVIC_MAX_UPLOAD_MB` | `50` | Upload limit |
| `CIVIC_TILE_URL`, `CIVIC_TILE_ATTRIBUTION` | OpenStreetMap | Base map; empty means none |
| `CIVIC_LOG_JSON`, `CIVIC_LOG_FILE` | `1`, `var/api.log` | Structured logs, rotated at 20 MB, 5 files |
| `CIVIC_METRICS_TOKEN` | empty | Bearer token for Prometheus scraping of `/api/metrics` |
| `CIVIC_BACKUP_DIR`, `CIVIC_BACKUP_KEEP` | `var/backups`, `14` | Backups |
| `CIVIC_PG_CONTAINER`, `CIVIC_PG_ADMIN_USER` | `argus-sandbox-db`, `polyoculus` | Container for `pg_dump` and `psql` (empty uses the bundled client against the DSN); role that may create the throw-away restore-drill database |
| `CIVIC_BSKY_HANDLE`, `CIVIC_BSKY_APP_PASSWORD` | empty | Bluesky session |
| `CIVIC_YOUTUBE_API_KEY` | empty | YouTube comments connector |
| `CIVIC_X_BEARER_TOKEN` | empty | X recent-search connector |
| `CIVIC_SMTP_HOST`, `CIVIC_SMTP_PORT`, `CIVIC_SMTP_USER`, `CIVIC_SMTP_PASSWORD`, `CIVIC_SMTP_FROM` | empty, `587` | Email delivery for alerts |

Everything else (sources, alert rules, taxonomy, departments, retention, notification targets) is configured in the dashboard and audited.

## Upgrades

Stop the service, update the code, start it. `civic/schema.sql` is idempotent and data migrations run once, recorded in `settings`. If `PROMPT_VERSION` changed, the Administration page offers "Re-analyse stale"; reviewer decisions survive. Take a backup first.
