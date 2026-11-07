# Civic Sentinel

**Evidence-linked civic sentiment and issue intelligence for Rajkot Municipal Corporation**
Problem statement PS000158 (Track 1, AI / NLP / CivicTech). Built on the ARGUS stack on the DGX Spark.

Civic Sentinel collects public, permitted online feedback about Rajkot's civic services, reads it in Gujarati, Hindi, English and code-mixed or romanised text, classifies civic category, issue type, kind of text, intent and sentiment with **calibrated probabilities**, attributes posts to places with explicit uncertainty, detects unusual rises and new topics, and presents all of it through a role-based dashboard, department summaries in which every claim cites its evidence, configurable alerts and exportable reports. It is decision support: it never files complaints, never acts on individuals, and never presents online activity as a poll of Rajkot's residents.

Start with `docs/SYSTEM.md` for the product and architecture, and `docs/TRACEABILITY.md` for how each PRD requirement was met.

## Product video

A 4 minute 42 second walkthrough of the running product on real pilot data, with captions: [Civic_Sentinel_Product_Video_720p.mp4](docs/video/Civic_Sentinel_Product_Video_720p.mp4), subtitles in [the .srt file](docs/video/Civic_Sentinel_Product_Video.srt). `video/` holds the scripts that film it from the product.

[![Product video poster](docs/video/poster.png)](docs/video/Civic_Sentinel_Product_Video_720p.mp4)

## What runs

| Layer | Component | Where |
|---|---|---|
| Decisions | **pplx-decider v1.2**: 27B "full" and 4.5B "flash" tiers, on the ARGUS model host | `127.0.0.1:30003` |
| Generation | **Gemma 4 12B** on SGLang with xgrammar JSON schemas | `127.0.0.1:30001` |
| Embeddings | **pplx-embed-v1**, 1024-d, same model host | `127.0.0.1:30003/v1/embeddings` |
| Storage | PostgreSQL 16 + pgvector + pg_trgm, database `civic` | `127.0.0.1:55433` |
| API and dashboard | FastAPI (`civic/api.py`) serving `web/`; the scheduler runs ingest, analysis, topics and alerts, summaries, reports, retention and backups | `127.0.0.1:8900` |

Why a *decider* and not a chat model for the labels: it reads the post and answers typed questions (one of N options, yes/no, a level on a scale) with a probability for every option. The dashboard's confidence numbers are those probabilities, which is what "confidence per prediction" and "correct the uncertain ones first" need. Gemma only does what a discriminator cannot: the English gist, location mentions, topic titles and grounded summaries.

## Pipeline

1. **Collect** (`civic/ingest.py`). Connectors are configuration: any RSS/Atom list (Reddit's public feeds, Times of India Rajkot, Indian Express Rajkot, DeshGujarat, TV9 Gujarati, YouTube channel feeds), Google and Bing News in three languages, Telegram previews, Mastodon, Bluesky, CSV/JSONL upload, a watched folder for complaint exports, and credentialed connectors for YouTube comments and X. Conditional GET, retries, per-feed back-off and honest per-feed health. Handles are redacted and bylines stripped before storage.
2. **Process and analyse** (`civic/nlp.py`). Script detection, gazetteer matching in three scripts, then the flash tier screens, the full tier labels six facets, the full tier again gives issue type and kind of text, Gemma writes the gist, and embeddings with a decider check cluster copies, translations and rewrites of one incident so that they count once. Uncertain results go to a verification queue with the reason. Posts are treated as untrusted input throughout.
3. **Detect** (`civic/analytics.py`, `civic/emerging.py`). Seven kinds of alert with transparent numbers and safeguards for thin history, single sources and changes in source activity; key-phrase bursts and novel embedding clusters. One situation is one alert. Synthetic data is out unless explicitly chosen.
4. **Review.** Analysts correct labels, confirm or reject locations, flag records and mark whole clusters. Originals stay; corrections override everywhere; re-analysis keeps human decisions.
5. **Act** (`civic/reports.py`). Department summaries whose every claim cites records, refused on thin evidence. Scheduled and custom reports in Markdown, HTML and PDF. Audited CSV exports. Webhook and email alerts.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m civic init            # schema, sources, alert rules, demo users
.venv/bin/python -m civic seed            # Rajkot gazetteer and 240 labelled synthetic posts
.venv/bin/python -m civic ingest          # all enabled connectors
.venv/bin/python -m civic backfill 6      # optional: six months of news history for baselines
.venv/bin/python -m civic analyze 500     # classify pending records
.venv/bin/python -m civic eval            # per-language and per-content-type results -> eval/REPORT.md
scripts/start.sh                          # API and dashboard on http://127.0.0.1:8900 (detached; scripts/stop.sh)
.venv/bin/python -m civic status          # sources, backlog, stale analyses, queue, alerts, topics
```

Demo accounts (pilot only, refused in production): `admin/admin123`, `muni/muni123`, `analyst/analyst123`, `dept_roads/dept123`, `viewer/viewer123`.

`docs/DEPLOYMENT.md` covers the permanent install, containers with TLS, every setting, and what production requires. `docs/RUNBOOK.md` covers operations, failure modes, backups and tests.

## Dashboard pages

Overview, Issue Explorer, Geographic Intelligence, Trends & Emerging, Department Analytics, Alerts Center, Reports, Annotation, Administration. Each user sees only what their role permits, and the server enforces it.

![Overview](docs/screenshot-overview.png)

## Evaluation

<!-- EVAL:START -->
Run of 2026-11-07, prompt version 2026-11-07.5.

**Real Rajkot records, held-out half.** 102 records sampled across sources and labelled blind by an AI annotator (Claude), not by qualified reviewers. The other 98 were used while refining the questions and are not reported as the result. Only 42 of these 102 are civic and almost all of those are news, so this measures reading the news accurately, not reading citizens' complaints.

| Slice | n | Category F1 / acc | Sentiment F1 / acc | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 102 | 0.70 / 0.91 | 0.82 / 0.83 | 0.49 / 0.95 | 1.00 | 0.94 | - |
| English | 81 | 0.72 / 0.94 | 0.87 / 0.93 | 1.00 / 1.00 | 1.00 | 0.96 | - |
| Gujarati | 15 | 0.48 / 0.73 | 0.65 / 0.60 | 0.44 / 0.80 | 1.00 | 0.78 | - |
| Hindi | 5 | 1.00 / 1.00 | 0.40 / 0.67 | 1.00 / 1.00 | 1.00 | 1.00 | - |
| code-mixed | 1 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 | 1.00 | 1.00 | - |

Relevance precision 0.9286, recall 0.9286. Issue type accuracy 0.8889 on 36 records; kind-of-text accuracy 0.9744. Macro-F1 runs over the labels present, some with very few examples, so accuracy is the steadier number. Gates on this set: category not met, sentiment pass.

**Labelled synthetic set.** 240 posts authored with their labels: every language, script, category, intent and sentiment, with sarcasm, negation, news style, multi-issue posts and near-duplicates. It validates the contract and the languages, not production accuracy, because the labels were written with the posts.

| Slice | n | Category F1 / acc | Sentiment F1 / acc | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 240 | 0.92 / 0.92 | 0.89 / 0.95 | 0.93 / 0.95 | 0.89 | 1.00 | 0.99 |
| English | 68 | 0.91 / 0.91 | 0.90 / 0.89 | 0.94 / 0.94 | 1.00 | 1.00 | 1.00 |
| Gujarati | 81 | 0.96 / 0.96 | 0.98 / 0.99 | 0.77 / 0.95 | 0.91 | 1.00 | 1.00 |
| Hindi | 61 | 0.93 / 0.93 | 0.93 / 0.96 | 0.97 / 0.97 | 0.93 | 1.00 | 0.98 |
| code-mixed | 30 | 0.76 / 0.80 | 0.48 / 0.93 | 0.54 / 0.93 | 0.50 | 1.00 | 1.00 |
| romanised gu/hi | 62 | 0.87 / 0.87 | 0.49 / 0.95 | 0.62 / 0.95 | 0.58 | 1.00 | 1.00 |

Gates on this set: category macro-F1 0.92 against 0.80 (pass); sentiment macro-F1 0.89 against 0.75 (pass). Sentiment is scored on civic records with a definite gold label; the strict five-label figure, which also counts the three posts whose gold label is 'uncertain', is 0.71. Accuracy is shown beside macro-F1 because macro-F1 on 240 posts is dominated by its rarest classes.

**Deployment status.** Restricted to a human-reviewed pilot (PRD 14.1): no reviewer-labelled, representative Rajkot set exists yet. Create one in the Annotation page.
<!-- EVAL:END -->

Full results, confusion matrices and content-type slices are in `eval/REPORT.md`; candidate models are compared in `eval/BENCHMARK.md`; performance against PRD section 11 is in `eval/NFR.md`.

## Tests

| Suite | What it covers | Needs |
|---|---|---|
| `pytest tests` | Authorisation across every route and role, ingestion failures and recovery, review, alerts, reports, retention and erasure, audit chain, taxonomy, annotation, evaluation, and in `test_hardening.py` each way an independent review found the system could lose, leak or misreport something | A test database; no GPU |
| `scripts/smoke_live.py` | The real models keep the contract the fakes assume, including prompt-injection attempts | Model services |
| `scripts/ui_check.py` | Every page for every role in a real browser, keyboard use, phone width, stored-XSS payloads, full workflows, WCAG 2.1 AA rules in both themes | Playwright, axe-core |
| `scripts/loadtest.py` | Dashboard latency at 100,000 records | Database |

## What this does not do yet

- **It mostly sees news.** Keyless sources carry little first-person complaint. X, Instagram and Facebook need access RMC must procure, and RMC's complaint export needs an arrangement; connectors or import paths exist for all but Meta's (`docs/SOURCE_FEASIBILITY.md`).
- **It is restricted to a human-reviewed pilot.** No reviewer-labelled, representative Rajkot set exists yet, so the PRD 14.1 gates have not been measured on the data they specify. The Annotation page is ready for that work.
- **Connectors for Bluesky sessions, YouTube comments and X are tested against simulated responses,** not the live services, because no credentials exist. Bluesky's public search refuses this network.
- **Ward polygons await RMC's map.** Places are approximate points: 23 checked against OpenStreetMap, 36 not found there and marked so.
- **Trend baselines are short,** and alerts on short history say so.
- **RMC's decisions remain open:** DPDP review, retention sign-off, source terms, independent security test, encryption at rest, user acceptance (`docs/SECURITY.md`, `docs/PRIVACY.md`, `docs/UAT.md`).

## Layout

```
civic/      config, db + schema.sql, scope (live/demo and department filter), taxonomy, models_client, nlp, ingest, analytics, emerging, reports,
            evaluation, annotation, metrics, notify, ops (backup), geoutil, auth, api
web/        the dashboard: index.html, app.js, app.css, vendor/ (Chart.js and Leaflet, served locally)
data/       gazetteer_rajkot.json, demo_posts.jsonl (synthetic, labelled), rajkot_silver.jsonl (AI-annotated keys and labels), english_words.txt.gz
scripts/    start, stop, smoke_live, ui_check, serve_ui_test, loadtest, docker_smoke, benchmark, prompt_lab, gen_docs, pilot_report, screenshots
video/      the scripts that film the product video from the running product
tests/      unit and integration tests
deploy/     user unit, Caddyfile
docs/       SYSTEM, TRACEABILITY, API, SCHEMA, DEPLOYMENT, RUNBOOK, PRIVACY, SECURITY, SOURCE_FEASIBILITY, UAT, PILOT_REPORT
eval/       REPORT, BENCHMARK, NFR
```
