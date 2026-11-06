# Civic Sentinel

**Evidence-linked civic sentiment and issue intelligence for Rajkot Municipal Corporation**
Problem statement PS000158 (Track 1, AI / NLP / CivicTech). Built on the ARGUS stack on the DGX Spark.

Civic Sentinel collects public, permitted online feedback about Rajkot's civic services, reads it in Gujarati,
Hindi, English and code-mixed/romanised text, classifies civic category, intent and sentiment with **calibrated
probabilities**, attributes posts to localities with explicit uncertainty, detects emerging and recurring concerns,
and presents all of it through a role-based dashboard, department summaries that cite their evidence, configurable
alerts and exportable reports. It is decision support: it never files complaints, never acts on individuals, and
never presents online activity as a poll of Rajkot's residents.

The full product and architecture description is `docs/SYSTEM.md`.

## What runs

| Layer | Component | Where |
|---|---|---|
| Decisions | **pplx-decider v1.2** - 27B "full" tier + 4.5B "flash" tier, served by the ARGUS model host (`~/argus/ops/modelhost`) | `127.0.0.1:30003` |
| Generation | **Gemma 4 12B** on SGLang with xgrammar JSON schemas (ARGUS tool build) | `127.0.0.1:30001` |
| Embeddings | **pplx-embed-v1** 1024-d dense, same model host | `127.0.0.1:30003/v1/embeddings` |
| Storage | PostgreSQL 16 + pgvector + pg_trgm (ARGUS sandbox container `argus-sandbox-db`), database `civic` | `127.0.0.1:55433` |
| API + UI | FastAPI (`civic/api.py`) serving `web/index.html`; APScheduler runs ingest / analyse / alerts + emerging / summaries / retention | `127.0.0.1:8900` |

Why a *decider* and not a chat model for the labels: the decider is a generative discriminator. It reads the post and
answers typed questions (one of N options, yes/no, or a level on a scale) with a probability for every option. The
dashboard's confidence numbers are those probabilities, measured on the model card to be calibrated, which is what
the PRD's "confidence per prediction" and "manual correction of uncertain findings" need. The 12B only does what a
discriminator cannot: write the one-line English gist, extract location mentions, title emerging topics and write
grounded summaries.

## Pipeline

1. **Collect** (`civic/ingest.py`) - connectors are configuration (`config.type`): `rss` for any feed list (Reddit's
   public Atom feeds for r/rajkot, r/gujarat and site search; Times of India Rajkot, Indian Express Rajkot,
   DeshGujarat and TV9 Gujarati; YouTube channel feeds for RMC's official channel, Sandesh, GSTV and Zee 24 Kalak),
   `gnews` and `bing-news` (English, Gujarati and Hindi queries), `telegram` public channel previews, `bluesky`,
   `mastodon`, `import` (CSV/JSONL of approved datasets) and the labelled `synthetic` set. State-wide feeds pass a
   Rajkot filter before storage; Reddit usernames are stripped; rate limits are honoured. Administrators add any
   RSS/Atom feed from the dashboard. Stable ids + content hashes deduplicate; every run is logged with
   fetched/inserted/duplicate counts; source health is visible in Administration and raises an alert.
2. **Process** (`civic/nlp.py`) - NFC normalisation, URL stripping, handle redaction (`@[user]`; handles are never
   stored), script detection (Gujarati / Devanagari / Latin / mixed), gazetteer matching in all three scripts plus
   romanised aliases, ward-number detection, and for romanised text a transparent English-share rule that settles
   "code-mixed" versus Gujarati/Hindi.
3. **Analyse** - flash tier screens relevance and language; full tier answers six facets in one request (primary
   category, secondary category, intent, sentiment, sentiment target, severity 0-4); the 12B produces gist, key
   phrases and location mentions under a strict JSON schema; the embedding collapses near-duplicates (cosine >= 0.92
   within 7 days) into clusters that count once. Low-confidence or borderline results go to the *needs verification*
   queue with their reasons. Every analysis records the prompt version; `reanalyze stale` re-labels after a change.
4. **Detect** (`civic/analytics.py`, `civic/emerging.py`) - alerts: per category and category x area volume vs the
   mean/sd of 28 days of same-length windows (z-score, minimum sample), negative-share drift (two-proportion z),
   locality repeats, source failures. Emerging topics: key-phrase bursts (observed vs expected over dedupe clusters)
   and novel embedding clusters (no close precedent in the baseline, single-linkage grouping, generator-written
   title). Every alert and topic stores its numbers and the record ids behind it.
5. **Review** - analysts mark records relevant / irrelevant / needs verification / corrected / excluded, correct
   labels and locations. Originals stay in `analyses`; the effective label is `COALESCE(correction, model)`; every
   review is audited, feeds the model-versus-reviewer agreement table, and survives re-analysis.
6. **Act** - department summaries are written only from retrieved records, must cite `[rec:ID]`, citations are
   verified against the evidence set (unverifiable ones are removed), and a department with fewer than 5 independent
   records gets "insufficient evidence" instead of prose. Daily/weekly/monthly reports and CSV exports (audited).

## Run it

```bash
cd ~/civic-sentinel
.venv/bin/python -m civic init            # schema, sources, alert rules, demo users
.venv/bin/python -m civic seed            # Rajkot gazetteer (78 entities) + 240 labelled synthetic posts
.venv/bin/python -m civic ingest          # all enabled live connectors
.venv/bin/python -m civic analyze 500     # classify pending records
.venv/bin/python -m civic reanalyze stale # re-label records analysed under an older prompt version
.venv/bin/python -m civic alerts          # evaluate alert rules
.venv/bin/python -m civic emerging        # phrase bursts + novel clusters
.venv/bin/python -m civic summaries 7     # grounded department summaries
.venv/bin/python -m civic report weekly   # markdown report into the reports table
.venv/bin/python -m civic eval            # accuracy + macro-F1 per task and per language -> eval/REPORT.md
.venv/bin/python -m civic status          # sources, backlog, stale analyses, queue, alerts, topics
scripts/start.sh                          # API + dashboard on http://127.0.0.1:8900 (detached; scripts/stop.sh)
.venv/bin/python -m pytest -q tests       # model-free tests (16)
```

Service unit: `deploy/civic-api.service` (`ln -s` into `~/.config/systemd/user/`, then `systemctl --user enable --now civic-api`).
The scheduler inside the API runs ingest every 10 min, analysis every 2 min, alerts and emerging topics every 10 min,
summaries hourly, retention purge every 6 h. Demo accounts: `admin/admin123`, `muni/muni123`, `analyst/analyst123`,
`dept_roads/dept123`, `viewer/viewer123` - change them before any real deployment.

## Dashboard pages

Overview - Issue Explorer (filters, evidence drawer, semantic search, CSV export) - Geographic Intelligence (Leaflet
map of locality centroids, coverage card) - Trends & Emerging (emerging topics with evidence, category series, baseline
table, weekly negative share, posting profiles) - Department Analytics (grounded summaries with citation chips) -
Alerts Center (status workflow, rule editor) - Reports - Administration (sources with add/enable/run/upload,
pipeline and re-analysis, users, audit log, retention, evaluation with confusion matrices and reviewer agreement,
model health). A banner is shown whenever synthetic records are present in the window.

## Evaluation

`python -m civic eval` scores the pipeline on the 240 labelled synthetic posts (accuracy and macro-F1 for category,
sentiment and intent; language accuracy; relevance F1; location recall) overall, per language and for romanised text,
prints confusion matrices, checks the PRD 14.1 gates (category >= 0.80, sentiment >= 0.75) and reports
model-versus-reviewer agreement from the live review workflow. Sentiment is scored on civic records with a definite
gold label (gold "uncertain" is an annotator abstention and is excluded; the strict five-label figure is printed
beside it). See `eval/REPORT.md`.

Run of 7 Nov 2026 (prompt version 2026-11-07.3, 240 posts): category macro-F1 **0.89** (gate PASS,
accuracy 0.89), sentiment macro-F1 **0.91** (gate PASS, accuracy 0.94 on 222 civic records with a definite
gold label; strict five-label figure 0.72), intent accuracy 0.93, language accuracy 0.91, relevance F1
0.91, location recall 0.99. Per language: Gujarati sentiment accuracy 0.96, Hindi 0.96, English
0.92, romanised 0.92. The weakest number is language identification of romanised text (0.65; the
"code-mixed" boundary is fuzzy even for the annotators), which is why the English-share rule and the share it computes are
stored with every analysis for reviewers to see.

**The gold labels were authored together with the synthetic posts, so this validates the contract and the
languages, not production accuracy; a reviewer-labelled Rajkot set must replace it before any deployment claim.**

## Honest limits

- Bluesky's public search refuses this network (HTTP 403); the connector is kept and works with a session. X,
  Instagram, Facebook and YouTube *comments* are not collected - access must be procured. Reddit feeds, both news
  aggregators, the four newsroom feeds, the four YouTube channel feeds, Telegram previews and Mastodon work today.
- Gazetteer coordinates are approximate locality centroids; ward membership needs the official RMC ward shapefile
  (18 placeholders are loaded). No post is ever given coordinates of its own.
- Trend baselines need history; with a few days of data the z-scores and burst scores are indicative only and the
  minimum-sample rules suppress most alerts and topics.
- One GB10 serves all four models; sustained throughput is roughly 12-15 relevant records per minute.
- PostGIS is not used (pgvector image); distance logic is centroid-based. Swap the image if ward polygons arrive.
- The DPDP Act 2023 review, retention policy sign-off and security testing in PRD 12 are RMC's decisions; the
  controls they need (RBAC on every route, audit log, retention purge, handle redaction, no profile enrichment) are in.

## Layout

```
civic/            config, db + schema.sql, models_client (decider / generator / embedder), nlp, ingest, analytics, emerging, auth, api
web/index.html    the dashboard (single file, Chart.js + Leaflet)
data/             gazetteer_rajkot.json, demo_posts.jsonl (synthetic, labelled), english_words.txt.gz (code-mix rule)
scripts/          eval.py, start.sh, stop.sh;  tests/  unit + smoke tests;  deploy/  systemd unit;  docs/  SYSTEM, API, runbook, privacy
```
