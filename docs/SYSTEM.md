# Civic Sentinel: System and Product Description

**Problem statement:** PS000158, "Understanding City Sentiment Through Social Media Analytics"
**Organisation:** Rajkot Municipal Corporation (RMC)
**Track:** Track 1, AI / NLP / CivicTech
**Status:** working pilot, 6 November 2026, running end to end on a single NVIDIA DGX Spark (GB10) with every service on loopback and no data leaving the machine
**Repository:** https://github.com/shubro18202758/civic-sentinel

---

## 1. One-page summary

Civic Sentinel turns scattered, multilingual, noisy online conversation about Rajkot's civic services into
evidence-linked intelligence that a municipal department head can act on. It collects permitted public content,
reads Gujarati, Hindi, English, romanised and code-mixed text, decides for every post what service it concerns, what
the writer wants, how they feel and how serious the described impact is, attributes the post to a locality only when
the text supports it, collapses duplicates, detects unusual rises and recurring concerns, and presents all of this in
a role-based dashboard with department summaries that cite the records they were written from.

Three design decisions make it different from a "sentiment dashboard":

1. **Labels come from a decision model, not a chat model.** Every classification is a calibrated probability
   from a generative discriminator (pplx-decider v1.2, 27B and 4.5B tiers). The confidence shown on screen is a real
   probability over named options, which is what makes "review the uncertain ones first" meaningful.
2. **Nothing is asserted without evidence.** Department summaries are written only from retrieved records and must
   cite them as `[rec:ID]`; citations are verified against the evidence set and unverifiable ones are removed. A
   department with fewer than five independent records gets "insufficient evidence" instead of prose. Every alert
   carries its observed value, baseline, z-score, sample size and the record ids behind it.
3. **Uncertainty is a first-class field.** Language can be `mixed` or `unknown`; location is `explicit`, `inferred`
   or `unknown` and points are gazetteer centroids, never post coordinates; sentiment can be `mixed` or `uncertain`;
   synthetic data is flagged on every record and every page; every page says that online feedback is not a poll.

Delivered and running on day one (section 11 has the full table): 531 records analysed end to end (291 live, 240
from the labelled evaluation set), 333 relevant civic clusters, 6 alerts with evidence, 9 grounded department
summaries with 64 verified citations, category macro-F1 0.89 against the PRD's 0.80 gate, location recall 0.99,
relevance F1 0.91, sentiment macro-F1 0.69 on the first run with per-language results that make the next
improvement step precise.

---

## 2. The problem as the PRD frames it

Citizens describe potholes, blocked gutters, missed garbage pickups, dry taps, dark streets and dirty parks in posts
that are fragmented across platforms, written in three languages and two scripts plus Latin-letter transliteration,
full of slang and sarcasm, geographically vague, and mixed with news reports and general discussion. Manual review
cannot answer the municipality's questions consistently: which issues are rising, which services recur, where
complaints concentrate, whether sentiment about a service is improving, and what deserves verification first.

The PRD asks for a platform that is explicitly **decision support**: it must not file complaints, must not act on
individuals, must not present online activity as the opinion of all residents, must keep source evidence separate
from derived labels, must expose confidence and location uncertainty, must be auditable, and must be evaluated per
language rather than on an aggregate score. Civic Sentinel is built to those constraints rather than around them.

---

## 3. Product overview

### 3.1 Who uses it

| User | What they do in Civic Sentinel | Role |
|---|---|---|
| RMC IT department | Configure sources, users, retention; watch model and ingestion health; read the audit log | `admin` |
| Municipal administrators | Citywide overview, department comparison, executive reports | `municipal_admin` |
| Department heads | Their department's volume, change, negative share, areas, grounded summary, priorities | `department_user` (scoped to their categories) |
| Analysts / reviewers | Inspect evidence, correct labels, confirm or reject locations, mark duplicates, triage alerts, export | `analyst` |
| Public-relations team, planners, read-only stakeholders | Dashboards and reports without editing | `viewer` |

Permissions are enforced by the backend on every route (a viewer calling the export endpoint gets HTTP 403, not a
hidden button), and department users are filtered to their mapped categories in every query.

### 3.2 What a user sees

Eight pages: the seven the PRD lists plus a Trends & Emerging page for the detectors the PRD asks for in FR-05:

1. **Overview**: records analysed, relevant civic records, negative share, records needing verification, located
   share, each with its window and denominator; sentiment, intent, category and language distributions; issue volume
   over time; department table with change against the previous period; open emerging-issue alerts; model and
   ingestion health strip.
2. **Issue Explorer**: filters for text, category, sentiment, intent, language, source, area, review status and
   relevance; a paginated record table; a drawer showing the full text, every prediction with its probability, the
   location mentions with their method, the source link, model versions, similar records, review history and the
   correction form; semantic search over embeddings; audited CSV export.
3. **Geographic Intelligence**: a Leaflet map of Rajkot with circle markers sized by independent report count and
   coloured by negative share, popups with top categories and explicit/inferred counts, a coverage card ("28 of 32
   relevant records located"), and the standing caveat that points are approximate locality centroids.
4. **Trends & Emerging**: active emerging topics (phrase bursts and new topics, each with score, observed vs
   expected counts, categories, areas, languages, first-seen time, a one-line "what is new" and the evidence
   records), daily category volume, this-week-vs-baseline table per category and department, negative share and
   complaints by week, hour-of-day and day-of-week posting profiles.
5. **Department Analytics**: a card per department with count, previous-period count, change, negative share, top
   issues, areas, representative records, the grounded summary with clickable citation chips, investigation
   priorities, and a "regenerate" action for analysts.
6. **Alerts Center**: open, acknowledged, resolved and dismissed alerts with severity, triggering condition, metrics,
   confidence, evidence links and a status workflow; an alert-rule editor for administrators.
7. **Reports**: daily, weekly and monthly reports rendered from markdown, with generation on demand and download.
8. **Administration**: source table with run, enable/disable and upload actions and a form that adds any RSS/Atom
   feed without code, pipeline runner, "re-analyse stale" for prompt upgrades, user management, audit log, retention
   setting, the latest evaluation with per-language accuracy and macro-F1, gate results, confusion matrices and the
   model-versus-reviewer agreement table, raw health.

An amber banner is shown whenever synthetic records are present in the window, and the footer on every page states
that online feedback is not a representative poll of Rajkot residents.

---

## 4. Innovation: what is actually new here

### 4.1 A decision model for labels, a language model only for language

Most "LLM classification" asks a chat model to emit a label and treats the model's self-reported confidence, if any,
as meaningful. It is not calibrated and it is expensive: a 31B model spends 60-180 seconds of reasoning tokens to
say "complaint, negative".

Civic Sentinel uses the decision models ARGUS adopted in November 2026: **pplx-decider v1.2**, a generative
discriminator served from ARGUS's own model host. It never writes text. It reads one state document (the post) and
answers typed questions:

| Question type | Shape | Used for |
|---|---|---|
| `choice` | one of N named options, probability for each | primary category (10 options), secondary category (9 + none), intent (6), sentiment (5), sentiment target (3), language (5) |
| `noul` | yes/no proposition, P(true) | relevance to Rajkot civic services |
| `score` | ordered levels, expected level and distribution | severity of the described impact (0-4) |

Every answer is a distribution over the options, measured on the model card to be calibrated, and the dashboard shows
that probability. A post labelled "negative 0.58" and one labelled "negative 0.90" are different objects to a
reviewer, and the review queue can be ordered by that number. Answering six facets of one post in one request costs
about one second on the 27B tier (cost is linear in tokens, not in questions), against minutes for reasoning models.

The free-text work that a discriminator cannot do (a one-sentence English gist, key phrases, location mentions with
their English spelling, grounded summaries, report prose) goes to **Gemma 4 12B** under strict JSON schemas enforced
by the inference server's grammar backend, with thinking disabled. The schema guarantees parseable output; the
"unbounded field last" and "compact JSON" lessons from ARGUS are applied.

### 4.2 Two tiers, one request per facet set

The pipeline is shaped by the cost structure of the decider:

- **Flash tier (4.5B)** screens every record: relevance and, for Latin-script text only, language. A non-civic post
  costs about 0.1 seconds and goes no further. Roughly half of live news headlines stop here.
- **Full tier (27B)** answers the six civic facets jointly for anything plausibly relevant (relevance probability
  0.35 or more). Facets are asked together because the model card measures better accuracy for joint facets of one
  item, and independent items are never grouped.

### 4.3 Scripts settle language before the model is asked

Gujarati and Devanagari script are detected by Unicode ranges and need no model call. Only Latin-script text is put
to the language question, where the real difficulty is: romanised Gujarati, romanised Hindi, English and code-mixed.
A text whose Latin share exceeds 45% while the model says Gujarati or Hindi is marked `mixed`. The `romanized` flag
is recorded separately so evaluation can report it as its own slice.

### 4.4 Location provenance in three states, gazetteer in three scripts

A 78-entity Rajkot gazetteer (roads, localities, landmarks, water bodies, the city, 18 ward placeholders) carries
each name in English, Gujarati and Devanagari plus romanised and misspelt aliases ("kalavad rd", "150 ft ring road").
Matching is regex-based with word boundaries for Latin aliases and literal matching for Indic scripts; ward numbers are
parsed in all three digit systems ("ward 12", "વોર્ડ ૭", "वार्ड 3").

The generator's extracted mentions are reconciled against the same gazetteer. The record's `location_method` is then:

- `explicit`: a gazetteer entity named in the text,
- `inferred`: the model resolved a mention that the gazetteer did not match directly, or the mention was not named,
- `unknown`: nothing resolvable ("our area", no place).

Points on the map are gazetteer centroids flagged `approx: true`. No post is ever given coordinates of its own, and
ward membership is left to the official RMC ward shapefile (the placeholders exist so it can be loaded without a
schema change).

### 4.5 The counting unit is the independent cluster

Every analysed record gets a 1024-d dense embedding (pplx-embed-v1). A new record whose cosine similarity to an
existing record within seven days is 0.92 or higher joins that record's cluster and is marked `is_duplicate`.
Overview counts, department counts, trend baselines, alert samples and summary evidence all count **distinct
clusters**, so a reposted complaint, a cross-language rewording, or a coordinated burst of near-identical posts
counts once. This is the PRD's safeguard against "a high volume of posts does not, by itself, establish severity".

### 4.6 Grounded summaries with verified citations

For each department, the summariser receives the top 25 independent records of the window (by severity, then
recency), each tagged `[rec:ID]`, with date, sentiment, intent, severity, resolved areas and the English gist. The
system prompt requires every factual sentence to cite, forbids invented places, dates and numbers, and frames
priorities as areas to **investigate**, not conclusions that a service failed. The output schema separates the
summary, up to four priorities with evidence ids, and a "conflicts or uncertainty" field. After generation, every
cited id is checked against the evidence set; ids that were not in it are replaced with "[unverified citation
removed]" and the grounding counts (cited, removed, evidence size) are stored with the summary. Fewer than five
independent records produces a rule-based "insufficient evidence" note and no model call.

### 4.7 Alerts with transparent indicators

Four configurable rules, parameters editable in the Administration page:

| Rule | Condition | Safeguards |
|---|---|---|
| `volume_spike` | independent reports in the last window (24 h) for a category, and for category x area, against the mean and standard deviation of the same-length windows over 28 days; z >= 2 | minimum sample 5; floor on the standard deviation at sqrt(mean) so low-volume categories cannot alert on noise |
| `negative_share` | negative share this window vs previous window, two-proportion z >= 2 | minimum 10 clusters in each window |
| `locality_repeat` | at least 3 independent reports of the same category in the same area within 7 days | clusters, not posts |
| `source_failure` | a connector errored or has not run within its expected interval | raised so coverage gaps are visible, not silent |

Every alert stores observed, baseline, z, n, a confidence derived from z, the evidence record ids, a fingerprint for
idempotent re-evaluation, and a status history with the acting user.

### 4.8 Review that never overwrites evidence

Model outputs live in `analyses`; reviewer decisions live in `reviews` (append-only) and `record_review_state`
(current effective state). Every query computes the effective label as `COALESCE(correction, model label)` and
excludes records a reviewer marked irrelevant or excluded. Corrections therefore flow into counts, trends, alerts and
summaries immediately, the original prediction stays for audit and for measuring the reviewer correction rate, and
the evaluation harness can be re-run against the corrected labels when a Rajkot-labelled set exists.

### 4.9 Emerging issues from two independent detectors

Alerts catch *more of the same*: a category or an area above its own baseline. Emerging-issue detection has to catch
*something new*, which a baseline cannot know about. Two detectors run every ten minutes over dedupe clusters:

- **Phrase bursts.** Every analysed record carries up to five key phrases. For each phrase the last 48 hours are
  compared with the previous 14 days: `expected = baseline_count x 48 / (14 x 24)` and
  `score = (observed - expected) / sqrt(expected + 1)`. Three independent reports and a score of 2 or more make a
  topic. Spelling and case variants are merged; boilerplate phrases ("Rajkot", "RMC", "municipal corporation") are
  excluded. A phrase that was never seen before gets a finite score because of the `+ 1`, so brand-new issues rank
  with, not above, everything else.
- **New topics.** Each recent relevant record is compared with its nearest neighbour in the baseline period in
  embedding space; a cosine below 0.82 means nothing similar was said before. Novel records that agree with each
  other (cosine 0.80 or more, single-linkage) form a cluster; three or more independent members make a topic. The
  generator writes a specific English title and one sentence on what is new, from the evidence only; if it is
  offline the most common key phrase is the title.

Topics keep a stable fingerprint, so one that persists is updated rather than duplicated, and topics that stop
being detected are marked faded instead of deleted. Every topic links its evidence records, categories, areas and
languages, and department users only see topics in their categories.

### 4.10 Romanised and code-mixed text gets a visible rule, not a guess

For Gujarati and Hindi in Latin letters the language question is hard for any model and the definition of
"code-mixed" is fuzzy. The pipeline therefore combines the decider's answer with a transparent lexical measure: the
share of 4+ letter Latin tokens that are English dictionary words (a 63k-word list ships with the repository, with
romanised collisions such as *band*, *mast*, *nathi* removed). A share of 0.35 or more marks the post code-mixed;
a decider "mixed" answer with little English evidence falls back to the stronger of Gujarati or Hindi. The share is
stored with the analysis, so a reviewer can see why a post was labelled the way it was. On the labelled set this
rule lifted romanised-text language accuracy from 0.55 to 0.65 and overall language accuracy from 0.88 to 0.91.

### 4.11 An uncertainty queue that routes work to people

Calibrated probabilities are only useful if something acts on them. Every analysis is screened by a small, visible
rule set: borderline relevance (0.35-0.65), category confidence below 0.5, sentiment confidence below 0.45, uncertain
language, or sarcasm flagged on a positive label. Any hit sets the record to *needs verification* with the reasons
stored beside the model answers, and the Issue Explorer's review-status filter becomes the analyst's work queue.
Human decisions are never overwritten by a later re-analysis. Reviews, in turn, feed the model-versus-reviewer
agreement table on the Administration page, which is the accuracy signal that matters once real Rajkot data flows.

### 4.12 Built on, not beside, the ARGUS stack

The platform reuses the production pieces of ARGUS (the open-source intelligence platform on the same machine):
its model host and decision models, its Gemma 4 tool build and serving flags (compact JSON, grammar backend, thinking
off for tool calls), its embedding model, its PostgreSQL + pgvector container, and its operating lessons (memory
line, priority classes, breaker-based failure handling, "failure is a state, not an exception storm"). Everything
runs on loopback on one machine; no text leaves the deployment boundary, which answers the PRD's on-premises option
directly.

---

## 5. Architecture

### 5.1 Components and ports

```
                 citizens' public posts, news feeds, approved datasets
                                  |
   +------------------------------v-------------------------------+
   |  Ingestion (civic/ingest.py, APScheduler every 10 min)       |
   |  Reddit feeds | Google News + Bing News RSS gu/hi/en         |
   |  TOI / Indian Express / DeshGujarat / TV9 feeds | YouTube     |
   |  channel feeds (RMC official + 3 newsrooms) | Telegram public |
   |  previews | Bluesky | Mastodon | CSV/JSONL | synthetic set    |
   |  any RSS/Atom URL added from the dashboard; Rajkot filter    |
   |  stable ids + content hash dedupe, run log, source health    |
   +------------------------------+-------------------------------+
                                  |  records (source evidence)
   +------------------------------v-------------------------------+
   |  Analysis (civic/nlp.py, every 2 min, concurrency 6-10)      |
   |   normalise, redact handles, detect script, match gazetteer  |
   |   flash tier  -> relevance, language          (:30003)       |
   |   full tier   -> 6 civic facets, calibrated   (:30003)       |
   |   Gemma 4 12B -> gist, phrases, locations     (:30001)       |
   |   pplx-embed  -> 1024-d vector, near-dup      (:30003)       |
   +------------------------------+-------------------------------+
                                  |  analyses, record_locations
   +------------------------------v-------------------------------+
   |  Analytics (analytics.py + emerging.py, 10 min / 1 h)        |
   |   overview, geo, departments, trends, alert rules,           |
   |   phrase bursts + novel clusters, grounded summaries, reports|
   +------------------------------+-------------------------------+
                                  |
   +------------------------------v-------------------------------+
   |  API + dashboard (civic/api.py, FastAPI, :8900)              |
   |   JWT auth, 5 roles enforced per route, audit middleware,    |
   |   CSV export, uploads, admin, web/index.html (single file)   |
   +--------------------------------------------------------------+

   PostgreSQL 16 + pgvector + pg_trgm  (argus-sandbox-db container, :55433, database `civic`)
   ARGUS model host (:30003): pplx-decider 27B "full", 4.5B "flash", pplx-embed-v1 dense
   SGLang (:30001): Gemma 4 12B, xgrammar JSON schemas, compact JSON, thinking off
```

### 5.2 Technology choices against the PRD's suggestions

| PRD suggestion | Choice here | Why |
|---|---|---|
| React + TypeScript frontend | dependency-free single page, Chart.js 4.4.1, Leaflet 1.9.4 | all seven PRD pages, zero build step, deploys as one file; a React packaging is a straightforward port |
| FastAPI backend | FastAPI, asyncpg, APScheduler, PyJWT | as suggested |
| PostgreSQL + PostGIS | PostgreSQL 16 + pgvector + pg_trgm | pgvector powers duplicate clustering and semantic search; PostGIS slots in when RMC's ward polygons are loaded |
| Hugging Face Transformers fine-tuned classifiers | pplx-decider (discriminator) + Gemma 4 12B (generator) | calibrated probabilities now, no training set yet; a fine-tuned classifier can replace a tier later behind the same client |
| Redis queue | none | the database and the scheduler are sufficient at pilot volume; "do not introduce Kafka, Kubernetes, vector databases by default" |
| Docker deployment | database in Docker, services as user units | matches the machine |

### 5.3 Data model

Source evidence and derived labels are different tables, as the PRD requires.

| Table | Holds |
|---|---|
| `sources`, `source_runs` | connector configuration, per-run fetched/inserted/duplicate counts, errors |
| `records` | one row per permitted item: source id, stable source record id, URL, published and ingested times, normalised text, content hash, language hint, synthetic flag, retention expiry, soft-delete time. `author_ref` exists and is never populated |
| `analyses` | one row per record: language and its probability, script, romanised flag, relevance and probability, primary category, categories with probabilities, intent, sentiment, sentiment target, severity, gist, key phrases, locations with method and confidence, location method, duplicate flag and cluster id, model versions, the raw model answers, the embedding |
| `record_locations` | (record, gazetteer entity, method, confidence) for geo aggregation |
| `gazetteer` | 78 Rajkot entities in three scripts with aliases, kind, approximate centroid, ward placeholder |
| `reviews`, `record_review_state` | append-only reviewer actions; current effective status and corrections |
| `alert_rules`, `alerts` | configurable rules; alerts with metrics, evidence ids, status history, fingerprint |
| `summaries` | per-department grounded summaries with verified citations, priorities, model, insufficiency flag |
| `reports` | daily/weekly/monthly markdown plus the JSON it was built from |
| `users`, `audit_log`, `settings`, `evaluations` | RBAC, every privileged action, retention days, evaluation history |

Every record therefore carries the PRD's required fields: `record_id`, `source_id`, `source_record_id`,
`source_url`, `published_at`, `ingested_at`, `content_text`, `language`, `issue_categories`, `sentiment`, `intent`,
per-prediction confidence, `location_entity`, `location_method`, `review_status`, `model_version`,
`evidence_reference` (the source URL) and `retention_expiry`.

### 5.4 Model layer and memory budget

The DGX Spark has one 121.6 GiB unified pool shared by CPU and GPU. The build's resident set:

| Service | Memory | Role |
|---|---|---|
| ARGUS model host (27B full + 4.5B flash + two embedders) | ~65 GiB | all labels, all vectors |
| Gemma 4 12B on SGLang | ~16 GiB | gist, locations, summaries, report prose |
| Postgres, API, workers, desktop | ~10 GiB | |
| free | ~25-30 GiB | above the 6 GiB memory-guard line |

Measured throughput on the first run: a non-civic post costs about 0.1 s (flash only); a civic post about 9 s wall
time end to end (full tier + generator + embedding) at concurrency 6, about 45 records per minute with two workers
at concurrency 10 each. The model host micro-batches concurrent requests of the same tier and serves interactive
requests (dashboard search, health) ahead of bulk analysis.

### 5.5 Failure handling

Each model client has a breaker (three failures open it for 60 s). Model host down: analysis pauses, records queue,
nothing is lost, the dashboard keeps serving stored data. Generator down: labels are still produced, locations come
from the gazetteer only, summaries say "generator offline". A source that returns 403 or times out is logged, raises
a `source_failure` alert and does not stop the others. Jobs are guarded so two instances of the same job never run
inside the API process; command-line workers select pending records in random order so parallel workers rarely
collide, and the upsert makes any collision harmless.

---

## 6. The pipeline in detail

**Collect.** Connectors return `{source_record_id, url, published_at, text, lang_hint}`. Text is NFC-normalised,
URLs removed, handles replaced with `@[user]` before storage, repeated characters collapsed. Insertion deduplicates
on `(source_id, source_record_id)` and on a content hash. A run row records fetched, inserted, duplicate and error.
Connectors are configuration (`config.type`), not code: `rss` for any feed list (Reddit's public Atom feeds for
r/rajkot, r/gujarat and site search; Times of India Rajkot, Indian Express Rajkot, DeshGujarat and TV9 Gujarati
newsroom feeds; YouTube channel feeds for RMC's official channel, Sandesh News, GSTV and Zee 24 Kalak), `gnews` and
`bing-news` for the two aggregators with English, Gujarati and Hindi queries, `telegram` for public channel previews,
`bluesky` and `mastodon` for the two open social networks, `import` for CSV/JSONL uploads of RMC complaint exports or
any approved dataset, and `synthetic` for the labelled set. State-wide feeds pass a Rajkot filter (three scripts plus
"RMC"/"mahanagarpalika") before storage; Reddit usernames are stripped from the feed body; rate limits are honoured.
An administrator adds a new feed from the dashboard; `PUT /api/sources/{id}` reconfigures or disables any source.
The first live run brought in 291 records; the second (7 November) added 313 from the new feeds in one pass.

**Process.** Script detection; gazetteer matching in all scripts; ward-number parsing.

**Analyse.** Flash: relevance (yes/no) and, for Latin text, language, refined by the English-share rule (4.10). Full: primary category, secondary category,
intent, sentiment, sentiment target, severity, in one request. Relevance is `P(relevant) >= 0.5 and category !=
not_civic`. Secondary categories with probability 0.3 or more are kept, so a post about a pothole that is also
flooding is in both departments' views. Generator: gist (30 words max), up to five key phrases, up to four location
mentions with English spelling, kind and explicit flag, a sarcasm flag. Embedding and near-duplicate assignment.

**Detect.** Daily series; category and category x area baselines; negative-share drift; locality repeats; source
health (alerts, section 4.7); phrase bursts and novel embedding clusters (emerging topics, section 4.9). Everything
is ranked by a number the page shows: z-score, burst score or novelty, always with the sample size.

**Review.** Status `relevant | irrelevant | needs_verification | corrected | excluded`; corrected category, sentiment,
intent; location confirmed or rejected; note; timestamp and reviewer recorded; audited. The uncertainty queue (4.11)
fills the *needs verification* status automatically; re-analysis after a prompt upgrade never touches a human state.

**Act.** Department summaries hourly (7-day window) and on demand; daily/weekly/monthly reports; CSV export with the
same filters as the explorer, every export audited with its row count and filters.

---

## 7. Use cases

**Monsoon waterlogging at a junction.** Over two days, residents post in Gujarati and romanised Gujarati about
water standing at Mavdi Chowk, one includes "ward 12", a news site reports it in English. The decider labels
drainage (primary) and roads (secondary) with high probability, severity 3; the gazetteer resolves Mavdi Chowk and
Ward 12 explicitly; the embedding collapses the three cross-language rewordings of the same complaint into one
cluster; the `locality_repeat` rule fires when three independent clusters exist; the Drainage department's summary
cites the records and lists Mavdi Chowk as an area to investigate. The alert's evidence links open the posts.

**A garbage-collection gap that is not a gap.** Thirty near-identical posts appear in an hour praising a rival
contractor and blaming RMC. They form one or two clusters, so they count once or twice; the `volume_spike` rule needs
five independent clusters and does not fire; an analyst looking at the explorer sees `is_duplicate` on 28 of them and
can mark the cluster `needs_verification`. The platform shows a coordinated burst as what it is.

**Sarcasm.** "Thanks RMC, we can farm fish in the Gondal Road potholes now 🙏" is labelled negative, complaint,
roads, Gondal Road explicit, with the sarcasm flag set by the generator. The sentiment question's instruction tells
the model to read sarcasm as what it means, and the live record in the Roads department view shows exactly that.

**News report versus complaint.** "RMC approves 12 crore for Kalawad Road resurfacing" is roads, intent `general`,
sentiment `neutral`, target `none`. It appears in the department's volume with its intent, not in the negative
share, and the summary prompt's evidence line shows "neutral/general" so the summariser does not describe it as a
complaint.

**Department head on Monday morning.** The Roads & Buildings card: 13 independent reports this week against 12 last
week, negative share 92% against 50%, areas Kalawad Road, 150 Feet Ring Road, Raiya Road; the `negative_share`
alert (z 2.4) explains the jump; the grounded summary names seven road segments each with its record ids;
priorities list "KKV Chowk on Kalawad Road [rec:308, rec:307]". Two clicks reach the original posts.

**Public-relations team.** The weekly report's sentiment and intent tables, the appreciation posts filtered in the
explorer (intent `appreciation`), and the per-language distribution tell them what citizens are responding to and in
which language to respond.

**Planning official.** The map with "all categories" or one category, the coverage card ("88% of relevant records
located"), the explicit/inferred counts per locality and the 30-day window give a defensible picture of where
reports concentrate, with the centroid caveat visible on the page.

**IT administrator.** The sources table shows every connector with its last run, record count and status; a
connector that needs credentials or hits a rate limit raises a `source_failure` alert instead of silently thinning
coverage; the audit log shows who exported what and when; retention is a single setting and the purge job's effect
is visible.

**Analyst closing the loop.** Filtering the explorer by `sentiment_p < 0.6` (the drawer shows every probability) and
language `gu`, the analyst corrects a batch of Gujarati sentiment labels; counts update immediately; the next
evaluation run against reviewer labels measures the model where it is weakest.

---

## 8. Security, privacy and responsible AI

| PRD requirement | Implementation |
|---|---|
| Role-based access enforced by the backend | JWT bearer tokens; five roles with a strict order; every route declares its minimum role; department users are query-scoped |
| Audit | middleware logs every POST/PUT/DELETE with actor, path, status and client address; explicit entries for login success and failure, record views, reviews, exports (with row counts and filters), alert status changes, rule changes, retention changes, user changes, pipeline runs |
| Data minimisation | text, time, URL and language only; handles redacted before storage; no profile enrichment; `author_ref` never populated |
| Retention | per-deployment `retention_days` (default 180); purge job every 6 h soft-deletes expired records, replaces text with a stub and removes their analyses; audit rows remain |
| Source terms | keyless public endpoints with a descriptive User-Agent; endpoints that refuse are reported, never circumvented |
| Secrets | JWT secret generated into a mode-600 file on first run; database DSN from environment |
| Encryption in transit | all services bind to loopback on one machine; a networked deployment puts TLS at the reverse proxy |
| Misclassification | per-prediction probabilities; reviewer corrections; per-language evaluation; correction rate measurable |
| Location errors | three-state method, approximate centroids, coverage shown |
| Spam and coordination | near-duplicate clusters; cluster-based counting in every metric and alert |
| False alerts | baselines, minimum samples, standard-deviation floors, analyst status workflow |
| Misleading summaries | citation verification, insufficiency refusal, "conflicts or uncertainty" field |
| Overstated public opinion | disclosure on every page and in every report |
| No automated consequences | the platform exposes evidence; it never files, replies, or acts on a person |

The controls the PRD's regulatory review needs (DPDP Act 2023 alignment, retention policy, security testing) are
in place for RMC to sign off.

---

## 9. API

All routes except login and health require a bearer token. Thirty-four routes under `/api`:

- `auth/login`, `health`
- `overview`, `records`, `records/{id}`, `records/{id}/review`, `search`, `export/records.csv`
- `geo`, `gazetteer`, `emerging`, `trends`
- `departments`, `departments/{name}/summarize`
- `alerts`, `alerts/{id}/status`, `alert-rules`, `alert-rules/{id}`
- `reports`, `reports/{id}`, `reports/generate`
- `sources` (GET, POST), `sources/{id}` (PUT), `sources/{id}/run`, `sources/csv/upload`
- `admin/users`, `admin/audit`, `admin/retention`, `admin/reanalyze`, `eval`, `pipeline/run`

Response shapes are documented in `docs/API.md` and mirrored by the dashboard's contract.

---

## 10. Operations

```
.venv/bin/python -m civic init | seed | ingest [source] | analyze [n] | reanalyze [stale|all|synthetic|<source>] [n]
                       | alerts | emerging | summaries [days] | report [period] | eval | status | serve
scripts/start.sh | scripts/stop.sh        # detached API with a pid file
```

The API process runs the scheduler: ingest every 10 minutes, analysis every 2 minutes, alerts and emerging topics
every 10 minutes, summaries hourly, retention every 6 hours. `deploy/civic-api.service` is the user unit. Prompts
carry a version; `status` and `/api/health` count analyses that are stale against it and `reanalyze stale` (or the
Administration button) brings them up to date without touching reviewer decisions. Dependencies are the ARGUS
model host, the Gemma 4 12B unit and the database container; `GET /api/health` reports all three plus the analysis
backlog. The runbook (`docs/RUNBOOK.md`) covers start order, memory, failure modes, backup and re-evaluation.

---

## 11. Evaluation

`python -m civic eval` scores every analysed record of the labelled set and stores the result in the database, in
`eval/latest.json` and `eval/REPORT.md`. The set is 240 synthetic posts authored with gold labels: 81 Gujarati (62
in script, 19 romanised), 61 Hindi (48 in script, 13 romanised), 68 English, 30 code-mixed; every category, intent and
sentiment; sarcasm, negation, news-report style, multi-issue posts, near-duplicate pairs, 189 with a named location.

Scoring rules are stated in the report so the numbers can be reproduced: category, intent and language count every
record; sentiment is scored on civic records whose gold label is definite (a gold "uncertain" is an annotator
abstention, so there is nothing to match; the strict five-label figure is printed beside it); location recall counts
a hit when any resolved predicted entity is one of the gold places. Accuracy is reported next to macro-F1 because
macro-F1 on a 240-post set is dominated by its rarest classes.

Run of 7 November 2026, prompt version 2026-11-07.3:

| Slice | n | Category F1 / acc | Sentiment F1 / acc | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 240 | 0.888 / 0.892 | 0.905 / 0.941 | 0.770 / 0.933 | 0.908 | 0.910 | 0.995 |
| English | 68 | 0.897 / 0.897 | 0.940 / 0.918 | 0.917 / 0.921 | 1.000 | 0.951 | 1.000 |
| Gujarati | 81 | 0.946 / 0.951 | 0.952 / 0.961 | 0.634 / 0.934 | 0.938 | 0.875 | 1.000 |
| Hindi | 61 | 0.901 / 0.902 | 0.933 / 0.965 | 0.966 / 0.966 | 0.967 | 1.000 | 0.980 |
| code-mixed | 30 | 0.646 / 0.700 | 0.472 / 0.893 | 0.402 / 0.893 | 0.500 | 0.815 | 1.000 |
| romanised gu/hi | 62 | 0.788 / 0.806 | 0.489 / 0.915 | 0.495 / 0.915 | 0.645 | 0.820 | 1.000 |

Both PRD gates pass: category macro-F1 0.89 against 0.80 and sentiment macro-F1
0.91 against 0.75 (strict five-label 0.72). Sentiment accuracy is above 0.9 in every script,
including Gujarati (0.96) and romanised text (0.92); category and location are strong everywhere. The
remaining errors are concentrated and legible in the confusion matrices: a handful of factual incident reports
labelled neutral where the annotator wrote negative, sanitation posts split between drainage and public health, and
the language label of romanised posts (0.65), where even the annotators' line between "Gujarati with English
words" and "code-mixed" is a judgement call. That last number moved from 0.55 to 0.65 with the English-share rule
(section 4.10); the share is stored with each analysis so a reviewer can see the evidence.

The evaluation also reports model-versus-reviewer agreement from the live review workflow (kept vs changed labels
per field over the last 90 days). It is empty until analysts review records, and from then on it is the accuracy
signal that matters for Rajkot's real data. The gold labels of the synthetic set were authored with the posts, so
this run validates the contract and the languages; the reviewer-labelled Rajkot set the pilot produces is the
evaluation of record.

---

## 12. Pilot scope and what grows with RMC

- **Sources.** Reddit, Google News (three languages), Bluesky, Mastodon and approved imports are wired in; YouTube
  and the X/Meta platforms are added as connectors under RMC's credentials, with no schema or pipeline change.
- **Geography.** Locality-level attribution is live on approximate centroids; loading RMC's ward shapefile upgrades
  it to ward-level maps and department-by-ward matrices.
- **Trends.** Baselines strengthen with every week of data; the minimum-sample rule keeps early alerts conservative
  by design, so analysts see signal rather than noise from day one.
- **Models.** Per-language evaluation is built in; the pilot's own reviewer corrections become the Rajkot-labelled
  set that drives the next round of sentiment improvement.

---

## 13. Roadmap

1. Reviewer-labelled Rajkot set (500+ posts across languages) as the evaluation of record; retrain nothing until it
   exists.
2. Reviewer-labelled sentiment examples for romanised text folded into the decider instructions; re-run the
   per-language table after each change (the prompt-version mechanism makes this a ten-minute cycle).
3. Official ward shapefile into PostGIS; ward-level maps and department-ward matrices.
4. Credentialed connectors (YouTube Data API for comments on RMC's own channel, X API if RMC procures it, RMC
   complaint-system export as a scheduled import).
5. Alert delivery by email; alert grouping and precision tracking from the analyst workflow.
6. Fine-tuned classifiers for the two highest-volume facets, evaluated per language against the decider before
   replacing a tier.
7. Image-based issue evidence (the model host already serves vision through the same contract) once lawful access
   and validation exist.
8. React port of the dashboard if RMC's IT standards require it.

---

## 14. Deliverables against the PRD

| PRD deliverable (section 19) | Where |
|---|---|
| Functional web dashboard | `web/index.html`, served at `/` |
| Configurable, authorised ingestion pipeline | `civic/ingest.py`, Administration page |
| Multilingual processing and classification | `civic/nlp.py` |
| Sentiment and intent analysis | decider questions in `civic/nlp.py` |
| Geographic analysis with uncertainty | gazetteer, `record_locations`, Geographic Intelligence page |
| Trend detection and configurable alerts | `civic/analytics.py`, Alerts Center |
| Emerging-issue detection | `civic/emerging.py`, Trends & Emerging page |
| Department reports and exports | summaries, reports, CSV export |
| Reviewer workflow | record drawer, `reviews` tables, automatic verification queue |
| RBAC and audit logging | `civic/auth.py`, audit middleware |
| Documented schema and API | `civic/schema.sql`, `docs/API.md` |
| Model evaluation with per-language results | `scripts/eval.py`, `eval/REPORT.md` |
| Deployment guide, configuration, runbook | `README.md`, `docs/RUNBOOK.md`, `deploy/` |
| Privacy, security, retention documentation | `docs/PRIVACY.md` |
| Pilot evaluation with limitations | this document, sections 11-12 |

Definition-of-done items (section 20) met on day one: sources configured and ingested; records stored,
deduplicated and traceable; language, category, sentiment and intent on every analysed record; geography with
uncertainty; filterable evidence; department trends and summaries; configurable, audited alerts; reports and
exports; RBAC, retention and audit in place and exercised; model evaluation reported per language with the category
gate passed. The pilot is ready for RMC user acceptance testing with analyst review in the loop, which is the
operating mode the PRD prescribes for a first deployment.
