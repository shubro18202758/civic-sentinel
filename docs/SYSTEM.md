# Civic Sentinel: System and Product Description

**Problem statement:** PS000158, "Understanding City Sentiment Through Social Media Analytics"
**Organisation:** Rajkot Municipal Corporation (RMC)
**Track:** Track 1, AI / NLP / CivicTech
**Status:** complete pilot, 7 November 2026, running end to end on one NVIDIA DGX Spark, with live public sources, every service on loopback, and all model inference on the machine. In line with PRD 14.1 it runs as a human-reviewed pilot until RMC's reviewers build the evaluation of record.
**Repository:** https://github.com/shubro18202758/civic-sentinel

---

## 1. One-page summary

Civic Sentinel turns scattered, multilingual, noisy online conversation about Rajkot's civic services into evidence-linked intelligence a municipal department head can act on. It collects permitted public content, reads Gujarati, Hindi, English, romanised and code-mixed text, decides for every post which service it concerns, what specific issue it raises, what kind of text it is, what the writer wants, how it reads and how serious the described impact is, attributes the post to a place only when the text supports it, collapses duplicates, detects unusual rises and new topics, and presents all of this in a role-based dashboard with department summaries in which every claim cites the records behind it.

Four design decisions make it different from a sentiment dashboard:

1. **Labels come from a decision model, not a chat model.** Every classification is a calibrated probability from a generative discriminator (pplx-decider v1.2, 27B and 4.5B tiers). The confidence on screen is a real probability over named options, which is what makes "review the uncertain ones first" meaningful.
2. **Nothing is asserted without evidence.** A department summary is a list of claims, each tied by schema to the records supporting it; a claim whose citations do not check out is dropped. Fewer than five independent records yields "insufficient evidence" instead of prose. Numbers in report prose must appear in the statistics they were written from. Every alert carries its observed value, baseline, sources, sample size and record ids.
3. **Uncertainty is a first-class field.** Language can be mixed, unknown or low-confidence. A location is explicit, from source metadata, inferred, reviewer-verified or unknown, and a post that only says "Rajkot" is not called located. Sentiment can be mixed or uncertain. Anything uncertain goes to a verification queue with the reason shown.
4. **Demonstration data can never pass for RMC statistics.** The labelled synthetic set is excluded from every live figure, alert, topic, summary and report unless someone explicitly chooses it, and then every page says so.

<!-- PILOT:START -->
Running now, on live data only: 1,081 records from 7 sources, 1,081 analysed, 446 about civic services (386 independent reports), 6 alerts raised, 1 emerging topics active, and 2 department summaries written with 7 declined for thin evidence. The 240 labelled synthetic posts are kept apart. Evaluation is in section 11; `docs/PILOT_REPORT.md` has the current indicators.
<!-- PILOT:END -->

---

## 2. The problem as the PRD frames it

Citizens describe potholes, blocked gutters, missed garbage pickups, dry taps, dark streets and dirty parks in posts fragmented across platforms, written in three languages and two scripts plus Latin-letter transliteration, full of slang and sarcasm, geographically vague, and mixed with news reports and general discussion. Manual review cannot answer the municipality's questions consistently: which issues are rising, which services recur, where complaints concentrate, whether sentiment about a service is improving, and what deserves verification first.

The PRD asks for a platform that is explicitly **decision support**: it must not file complaints, must not act on individuals, must not present online activity as the opinion of all residents, must keep source evidence separate from derived labels, must expose confidence and location uncertainty, must be auditable, and must be evaluated per language rather than on an aggregate score. Civic Sentinel is built to those constraints.

---

## 3. Product overview

### 3.1 Who uses it

| User | What they do in Civic Sentinel | Role |
|---|---|---|
| RMC IT department | Configure sources, users, taxonomy, retention, backups; watch ingestion and model health; handle deletion requests | `admin` |
| Municipal administrators | Citywide overview, department comparison, alert configuration, consolidated reports, audit log, pilot indicators | `municipal_admin` |
| Department heads | Their department's volume, change, issue types, areas, grounded summary, priorities and evidence | `department_user`, scoped everywhere to their categories |
| Analysts and reviewers | Inspect evidence, correct labels, confirm or reject locations, flag and mark records, triage alerts, label evaluation sets, export | `analyst` |
| Public relations, planners, read-only stakeholders | Dashboards and reports without source text | `viewer` |

Permissions are enforced by the server on every route: a viewer calling the export endpoint gets HTTP 403, not a hidden button. A test walks the route table and fails if any route lacks a permission, and checks every route for anonymous callers and for each role outside its permission.

### 3.2 What a user sees

Nine pages: the seven the PRD lists, plus Trends & Emerging and Annotation. A window selector (1 to 180 days or a custom date range) and a data selector (live sources, live plus demo set, demo set only) apply throughout.

1. **Overview:** records analysed, independent civic reports, negative share, records needing verification, located share, each with its window and denominator; sentiment, intent, category, language and kind-of-text distributions with data tables behind the charts; issue volume over time; department table with change against the previous period; emerging topics and open alerts with evidence; model and ingestion health.
2. **Issue Explorer:** filters for text, category, issue type, kind of text, sentiment, intent, language, source, area, review status, flag, relevance and lowest confidence, plus sorting by date, least confident or most severe; one button opens the review queue. A drawer shows the full text, every prediction with its probability, why the record needs a person, locations with their evidence and review state, provenance, model and prompt versions, retention date, similar records, review history and the correction form. Semantic search works across languages. CSV export follows the filters and is audited.
3. **Geographic Intelligence:** a Leaflet map of Rajkot with circles sized by independent report count and coloured by negative share; popups with top categories and evidence counts; a coverage card separating reports that name a place in the city, those that say only Rajkot and those with no location; a ward table, with polygons once RMC's boundaries are uploaded.
4. **Trends & Emerging:** active emerging topics (phrase bursts and new topics, with score, observed against expected, categories, areas, languages, first-seen time, a one-line "what is new" and evidence), daily category volume, this week against the baseline, negative share and complaints by week, hour-of-day and day-of-week profiles.
5. **Department Analytics:** a card per department with count, previous count, change, negative share, recurring issue types, areas, the grounded summary with clickable citations and its grounding counts, investigation priorities, uncertain or conflicting findings, representative records, and regeneration for analysts.
6. **Alerts Center:** alerts filtered by status and kind, with severity, condition, window, category or area, sources, metrics, confidence, flags such as "one source" or "short history", how many days the condition has held, evidence and a status workflow with notes. Rule thresholds and webhook or email delivery are edited here by those permitted.
7. **Reports:** scheduled daily, weekly and monthly reports, any custom period on demand, a historical comparison table, and download as Markdown, HTML or PDF with Gujarati and Devanagari rendered correctly. Each role sees its own cut of a report.
8. **Annotation:** reviewers draw a stratified sample of real records and label them blind to the model's answers. The evaluation scores the model against those labels and reports Cohen's kappa between annotators. This is how the PRD's evaluation of record gets built.
9. **Administration:** pilot indicators from PRD section 14; sources with health, per-feed detail, run, enable, retention and add-a-feed; pipeline runner and re-analysis; the evaluation; system health and job status; backups and restore drills; retention, deletion requests and their register; ward upload and demo-data switch; users and roles; taxonomy editor; audit log with filters, export and chain verification.

The footer on every page states that online feedback is not a representative poll of Rajkot residents. An amber banner appears whenever synthetic records are in the figures.

---

## 4. Innovation: what is actually new here

### 4.1 A decision model for labels, a language model only for language

Most "LLM classification" asks a chat model to emit a label and treats its self-reported confidence, if any, as meaningful. Civic Sentinel uses **pplx-decider v1.2**, a generative discriminator served from the ARGUS model host. It never writes text. It reads one state document (the post) and answers typed questions:

| Question type | Shape | Used for |
|---|---|---|
| `choice` | one of N named options, probability for each | primary category, secondary category, intent, sentiment, sentiment target, language, issue type, kind of text |
| `noul` | yes/no proposition, P(true) | relevance to Rajkot civic services |
| `score` | ordered levels, expected level and distribution | severity of the described impact (0-4) |

A post labelled "negative 0.58" and one labelled "negative 0.90" are different objects to a reviewer, and the queue is ordered by that number. Because a discriminator only scores the options it is given, a post cannot talk it into a different kind of answer.

The free-text work a discriminator cannot do (a one-sentence English gist, key phrases, location mentions with their English spelling, grounded summaries, report prose) goes to **Gemma 4 12B** under strict JSON schemas enforced by the inference server's grammar backend, with thinking disabled.

### 4.2 Three requests, in order of cost

- **Flash tier (4.5B)** screens every record: relevance and, for Latin-script text only, language. A non-civic post costs about 0.1 seconds and goes no further.
- **Full tier (27B)** answers six civic facets jointly for anything plausibly relevant, and for any post naming the corporation or an office-holder, because the fast screen under-rated those on real data. Its category question has "not civic" as an option and settles relevance.
- **Full tier again** for relevant posts: the issue type within the chosen category, and the kind of text (first-hand report, news item, official notice, discussion, question). The model host allows six questions per request, and an issue list conditioned on the category is more accurate than one long list. This is what tells an actual complaint from a news report, as FR-03 asks.

### 4.3 Scripts settle language before the model is asked

Gujarati and Devanagari are detected by Unicode ranges and need no model call. Only Latin-script text goes to the language question, where the real difficulty is. A language guess below 0.40 becomes `unknown`, with the guess kept for audit, rather than forcing every post into a language.

### 4.4 Location provenance, gazetteer in three scripts

A 78-entity Rajkot gazetteer (roads, localities, landmarks, water bodies, the city, 18 wards) carries each name in English, Gujarati and Devanagari plus romanised and misspelt aliases. Matching is regex-based with word boundaries for Latin aliases and literal for Indic scripts; ward numbers are parsed in all three digit systems; hashtags are split so that `#KalawadRoad` matches. Twenty-three places have points checked against OpenStreetMap on 7 November 2026; the others are marked approximate.

The record's location evidence is then one of: `explicit` (a place named in the text), `metadata` (a location or ward column in an approved dataset), `inferred`, `human` (a reviewer confirmed or added it), or `unknown`. Points on the map are centroids flagged approximate, and no post is given coordinates of its own. A reviewer can confirm or reject each association; a rejected place leaves every map and count and stays rejected through re-analysis. When RMC's ward GeoJSON is uploaded, point-in-polygon assigns each locality its ward, without needing PostGIS.

### 4.5 The counting unit is the incident

A count of posts says little: one story syndicated by ten outlets is one event, and a volume of posts does not by itself establish severity. So every metric counts **distinct clusters**, built in two steps:

1. **Copies.** Every analysed record gets a 1024-d embedding. A record within 0.88 cosine of another within seven days joins its cluster. The threshold was measured on these embeddings: identical syndicated stories score 0.89-0.90.
2. **The same incident in other words.** Translations and rewrites sit far below that: the labelled pairs in English and Hindi or Gujarati score only 0.53 to 0.84, while unrelated posts of one category can reach 0.57. So embeddings only propose: up to three neighbours of the same category within seven days and above 0.50 cosine go to the decider, which is asked whether the two posts report the same problem at the same place at the same time. At 0.85 it joined all nine labelled pairs and nothing else in the labelled set, and on real news it joined reports of one event across languages and publishers.

Assignment is serialised, so reports arriving in the same batch still find each other. The dashboard shows both numbers: posts, and independent reports. Exact reposts are kept on social sources, because many accounts posting the same words is itself the signal behind the `suspicious_volume` alert, which looks only at near-identical posts, so that many people describing one incident in their own words is not called coordination. On news sources they are dropped as noise.

### 4.6 Grounded summaries with verified citations

For each department the summariser receives the top 25 independent records of the window, each tagged `[rec:ID]` with date, sentiment, intent, issue type, severity, resolved areas and gist, delimited as untrusted data. The output schema has no free-standing summary field: it is a list of claims, each of which must carry record ids, plus priorities with evidence ids and a separate "conflicts or uncertainty" field. After generation every id is checked against the evidence set; a claim with no valid citation is dropped, and the grounding counts (cited, removed, evidence size) are stored and shown. Fewer than five independent records produces a rule-based note and no model call. If a department's evidence has not changed, no model call and no new row. On erasure of a record, any summary citing it is removed and rewritten at the next refresh.

### 4.7 Alerts that know what they are not sure of

Seven kinds of alert, with thresholds editable by municipal administrators and every change audited. A further rule, `emerging_topics`, holds the settings of the topic detector (minimum score 2.0) that feeds the `emerging_topic` alert (minimum score 3.0):

| Rule | Condition | Safeguards |
|---|---|---|
| `volume_spike` | independent reports in the last 24 h for a category, and for category and area, against same-length windows over 28 days; z of at least 2 | minimum sample; only windows in which sources were producing count as baseline, since silence is not "zero complaints"; expectation scaled up if all sources rose together; flags and lower severity for one source, a new source or a short history |
| `negative_share` | negative share this window against the previous, two-proportion z of at least 2 | minimum 10 reports each way; both halves of the window must be above the previous share, so a one-day blip does not count |
| `locality_repeat` | at least 3 independent reports of one service in one named place in 7 days | the city as a whole is not an area |
| `multi_source_rise` | a category rising in at least two sources at once against the previous 3 days | minimum total and ratio |
| `suspicious_volume` | at least 5 near-identical posts on social and forum sources in 24 h | shown for verification; news syndication does not count |
| `emerging_topic` | an emerging topic scoring at least 3 | carries the topic's numbers and evidence |
| `source_failure` | a connector failed, is in back-off or stale, or one of its feeds keeps failing | "needs credentials" is a configuration state, not an outage |

One situation is one alert however long it lasts, with a count of the days it has held. A dismissed condition stays quiet for a week and a resolved one for three days, unless it gets worse: a higher severity or double the count. An acknowledged alert whose severity rises reopens and notifies again. An open or acknowledged alert clears itself after 72 hours without recurring, and a clear does not count as a human verdict. For volume spikes, confidence is one minus the Poisson tail probability of the observed count under the expected rate, discounted for short baselines; the other rules use their own measure, shown on the alert. New alerts can go to a webhook or email by severity and kind; messages carry the title and condition, and email adds a link when `CIVIC_PUBLIC_URL` is set. They never carry source text.

### 4.8 Review that never overwrites evidence

Records hold the source text, analyses the model's answers, reviews an append-only history, and record_review_state the current effect. Every query computes the effective label from correction over model, and leaves out what a reviewer marked irrelevant, excluded, duplicate, misleading or low quality. Corrections therefore flow into counts, trends, alerts and summaries immediately, the original stays for audit and for measuring agreement, and re-analysis after a prompt change touches no human decision. One action marks every copy in a near-duplicate cluster.

### 4.9 Emerging issues from two independent detectors

Alerts catch *more of the same*. Emerging-issue detection has to catch *something new*, which a baseline cannot know about. Two detectors run every ten minutes over independent reports:

- **Phrase bursts.** For each key phrase the last 48 hours are compared with the previous 14 days: `expected = baseline_count x 48 / (14 x 24)` and `score = (observed - expected) / sqrt(expected + 1)`. Three independent reports and a score of 2 make a topic. Case and spelling variants merge; institution names such as "Rajkot municipality" are excluded.
- **New topics.** Each recent relevant record is compared with its nearest neighbour in the baseline period; a cosine below 0.62 means nothing similar was said before. Novel records that agree with each other (0.62, single-linkage) form a cluster; three independent members make a topic. The generator titles it from the evidence only.

Topics keep a stable identity, so one that persists is updated rather than duplicated, and one that stops being detected fades.

### 4.10 Romanised and code-mixed text gets a visible rule

For Gujarati and Hindi in Latin letters, the decider's answer is combined with a lexical measure: the share of all Latin tokens that are English dictionary words of four or more letters. A share of 0.35 or more marks the post code-mixed; a decider "mixed" with little English evidence falls back to the stronger of Gujarati or Hindi. The share is stored with the analysis so a reviewer can see why.

### 4.11 An uncertainty queue that routes work to people

Calibrated probabilities are only useful if something acts on them. Every analysis passes a small, visible rule set: borderline relevance, category confidence below 0.5, sentiment confidence below 0.45, uncertain language, sarcasm on a positive label, or text addressed to an AI system. Any hit sets the record to *needs verification* with the reasons stored, shown in the drawer and listed in the department's uncertain findings. Human decisions are never overwritten by a later re-analysis.

### 4.12 Public text is treated as hostile

A post is untrusted input, and four independent defences follow from that. Labels come from a discriminator that can only score the options offered. The generator sees each post between delimiters with an instruction to describe rather than obey, and a post addressed to an AI system is not sent to the generator at all: a person reads it. Numbers in generated report prose must appear in the statistics. In the browser, all text is escaped under a Content-Security-Policy with no inline script, only `http(s)` links are ever stored, and CSV cells that would run as formulas are neutralised. These are tested with planted payloads, including against the real generator.

### 4.13 Building the evaluation of record

The PRD's strongest requirement is a representative, manually labelled set, and no software can supply the labellers. What it can do is make the work easy and rigorous, so the Annotation page draws a sample stratified by source and language, hides the model's answers, supports double-labelling with Cohen's kappa, and plugs the result straight into the evaluation. Until then, 200 real records labelled blind by an AI annotator give a first honest look at real data, split so that the half used to refine questions is not the half reported.

### 4.14 Built on the ARGUS stack

The platform reuses the production pieces of ARGUS on the same machine: its model host and decision models, its Gemma 4 tool build and serving flags, its embedding model, its PostgreSQL and pgvector container, and its operating lessons (memory line, priority classes, breaker-based failure handling). Everything runs on loopback on one machine, and no text goes to an external AI service, which answers the PRD's on-premises option directly.

---

## 5. Architecture

### 5.1 Components and ports

```
                 public posts, news feeds, approved datasets
                                  |
   +------------------------------v-------------------------------+
   |  Ingestion (civic/ingest.py, every 10 min, sources in        |
   |  parallel)  Reddit feeds | Google + Bing News gu/hi/en |     |
   |  TOI / Indian Express / DeshGujarat / TV9 | YouTube channels |
   |  Telegram previews | Mastodon | Bluesky | any RSS/Atom added |
   |  CSV/JSONL upload | folder pick-up | credentialed: YouTube   |
   |  comments, X | conditional GET, retry, back-off, per-feed    |
   |  health | stable ids + hashes | erasure tombstones           |
   +------------------------------+-------------------------------+
                                  |  records (source evidence)
   +------------------------------v-------------------------------+
   |  Analysis (civic/nlp.py, every 2 min)                        |
   |   redact handles, normalise, detect script, gazetteer        |
   |   flash tier  -> relevance, language          (:30003)       |
   |   full tier   -> 6 civic facets, calibrated   (:30003)       |
   |   full tier   -> issue type, kind of text     (:30003)       |
   |   Gemma 4 12B -> gist, phrases, locations     (:30001)       |
   |   pplx-embed  -> 1024-d vector, near-dup      (:30003)       |
   |   flash tier  -> same incident? (close pairs) (:30003)       |
   +------------------------------+-------------------------------+
                                  |  analyses, record_locations
   +------------------------------v-------------------------------+
   |  Analytics (analytics, emerging, reports)                    |
   |   scoped view: live only unless asked, department scoped     |
   |   7 alert rules, phrase bursts, novel clusters, grounded     |
   |   summaries, scheduled reports, PRD 14 indicators            |
   +------------------------------+-------------------------------+
                                  |
   +------------------------------v-------------------------------+
   |  API + dashboard (civic/api.py, FastAPI, :8900)              |
   |   JWT, per-route permissions, hash-chained audit, security   |
   |   headers, CSV/PDF export, Annotation, Administration        |
   |   web/ (no build step; Chart.js and Leaflet served locally)  |
   +--------------------------------------------------------------+

   PostgreSQL 16 + pgvector + pg_trgm          (:55433, database civic)
   ARGUS model host (:30003): pplx-decider 27B "full", 4.5B "flash", pplx-embed-v1
   SGLang (:30001): Gemma 4 12B, xgrammar JSON schemas, thinking off
```

### 5.2 Technology choices against the PRD's suggestions

| PRD suggestion | Choice here | Why |
|---|---|---|
| React + TypeScript frontend | Plain JavaScript with no build step, Chart.js 4.4.1, Leaflet 1.9.4, served locally | All required pages, no toolchain to maintain, strict CSP; a React port is possible if RMC's standards require it |
| FastAPI backend | FastAPI, asyncpg, APScheduler, PyJWT | As suggested |
| PostgreSQL + PostGIS | PostgreSQL 16 + pgvector + pg_trgm; ward logic in Python | pgvector powers duplicate clustering and semantic search. Point-in-polygon over a few dozen ward polygons does not need PostGIS, which can be added if RMC needs spatial queries |
| Fine-tuned Transformers classifiers | pplx-decider (discriminator) + Gemma 4 12B (generator) | Calibrated probabilities now, with no training set yet. `eval/BENCHMARK.md` compares candidates; a fine-tuned classifier can replace a tier behind the same client later |
| Redis queue | None | The database and scheduler are enough at pilot volume, as the PRD advises |
| Docker | `Dockerfile`, `docker-compose.yml` with database and TLS proxy | The pilot itself runs on user units beside the ARGUS services |
| Structured logs and metrics | JSON logs with rotation; Prometheus `/api/metrics` | As suggested |

### 5.3 Data model

Source evidence, derived labels and human judgement are different tables. `docs/SCHEMA.md` lists every table and column, generated from the live catalog.

| Table | Holds |
|---|---|
| `sources`, `source_runs`, `source_feed_state` | Connector configuration; per-run counts and per-feed outcomes; validators and back-off per feed |
| `records` | One row per permitted item: source ids, link, publication and ingestion times, original text with handles redacted, content hash, synthetic flag, retention expiry, source metadata. `author_ref` exists and is never populated |
| `analyses`, `analysis_failures` | Every prediction with its probability, gist, key phrases, locations, duplicate cluster, model and prompt versions, raw model answers, embedding; records the pipeline could not finish |
| `record_locations`, `gazetteer`, `ward_boundaries` | Record-to-place links with evidence and review status; the directory; optional polygons |
| `reviews`, `record_review_state` | Append-only reviewer actions; current status, corrections and flags |
| `alert_rules`, `alerts`, `notifications`, `emerging_topics` | Rules; alerts with metrics, evidence, flags, history; delivery log; topics |
| `summaries`, `reports` | Grounded summaries with citations and grounding counts; reports with the statistics behind them |
| `users`, `audit_log`, `settings`, `heartbeats` | Accounts; hash-chained audit trail; operating settings; uptime samples |
| `evaluations`, `gold_labels`, `annotation_sets`, `annotation_tasks` | Evaluation history; labels used only for evaluation, per set and annotator; labelling work |
| `deletion_requests`, `erasure_tombstones` | The deletion register; hashes that stop an erased item returning |

Every record carries the fields PRD 9.1 names; the CSV export's header is checked against that list by a test.

### 5.4 Model layer and memory budget

The DGX Spark has one 121.6 GiB unified pool shared by CPU and GPU:

| Service | Memory | Role |
|---|---|---|
| ARGUS model host (27B full + 4.5B flash + embedders) | ~65 GiB | All labels, all vectors |
| Gemma 4 12B on SGLang | ~16 GiB | Gist, locations, summaries, report prose |
| Postgres, API, desktop | ~10 GiB | |
| Free | ~25-30 GiB | Above the 6 GiB memory-guard line |

At concurrency 4 a civic post takes about 12 s end to end, so about 15 per minute; a non-civic post costs one flash call and an embedding. Interactive calls such as dashboard search go ahead of the bulk queue.

### 5.5 Failure handling

Each model client has a breaker (three failures open it for 60 s). Model host down: analysis pauses, records wait, nothing is lost, the dashboard serves stored data. Generator down: labels continue, locations come from the gazetteer, reports use a rule-based summary, topics fall back to key phrases. A failing source is logged per feed, backed off (429 by at least 15 minutes, 401/403/404 by six hours, others doubling from five minutes) and alerted on, and does not hold up the others. One record that keeps failing is retried five times, then set aside and counted against reliability. A crash in one connector stays in that connector. The API refuses to start in production on default secrets.

---

## 6. The pipeline in detail

**Collect.** Connectors are configuration (`config.type`), not code, and return `{source_record_id, url, published_at, text, lang_hint}`. Original wording is stored with only handles replaced. Insertion deduplicates on `(source_id, source_record_id)` and, within one non-social source, on a content hash; hashes of erased items block them for good. Every fetch uses conditional GET where the server supports it. A run records fetched, inserted, duplicates and each feed's outcome. A source's health is derived from its feeds: `ok`, `partial`, `error`, `cooldown`, `empty` or `needs_credentials`. State-wide feeds keep an item only if it names Rajkot or RMC; "municipal corporation" alone also matches every other city. Feeds added by an administrator must be public addresses. `python -m civic backfill` reaches back months of Google News to give baselines history, marked so that the freshness indicator and the analysis queue treat it last.

**Process.** NFC normalisation, URL and handle handling, script detection, hashtag splitting, gazetteer matching in all scripts, ward-number parsing.

**Analyse.** As in 4.2. A record is relevant when the full tier's category is civic and the screen did not rule it out. Secondary categories with probability 0.3 or more are kept, so a post about a pothole that is also flooding counts in both departments' views. Generator: gist of at most 30 words, up to five key phrases, up to four location mentions, a sarcasm flag.

**Detect.** Sections 4.7 and 4.9. Everything is ranked by a number the page shows, always with its sample size.

**Review.** Status `relevant | irrelevant | needs_verification | corrected | excluded`; corrected category, issue type, sentiment, intent and language; flags `duplicate | misleading | low_quality`; location confirm, reject or add; note, reviewer and time recorded; audited.

**Act.** Department summaries hourly and on demand; scheduled and custom reports; CSV export of records, alerts, departments, topics and corrections, each audited.

---

## 7. How it behaves

These walk through the behaviour the tests cover; the place names are examples.

**Waterlogging at a junction.** Over two days residents post in Gujarati and romanised Gujarati about water standing at Mavdi Chowk, and a news site reports it in English. The decider labels drainage with issue type waterlogging; the gazetteer resolves Mavdi Chowk explicitly; the rewordings and the translation are confirmed as one incident and count once; `locality_repeat` fires once three separate incidents have been reported there; the Drainage summary cites the records and lists the place to investigate.

**A burst that is not a gap.** Thirty near-identical posts appear in an hour blaming RMC. They form one cluster, so they count once in every metric; `volume_spike` does not fire; `suspicious_volume` raises a low alert saying so; one action marks the whole cluster for verification.

**Sarcasm.** "Thanks RMC, we can farm fish in the Gondal Road potholes now" reads as negative, complaint, roads, pothole, with the place explicit and the sarcasm flag set.

**News against complaint.** "RMC approves 12 crore for Kalawad Road resurfacing" is roads, kind of text news, intent general, sentiment neutral. It counts in the department's volume with its kind shown, and the summary prompt sees "neutral/general" so it is not described as a complaint.

**A serious incident.** A report that a child was killed by a dumper on a named road is traffic, road safety, intent general: a serious event is not automatically a complaint about RMC, as FR-04 requires.

**A department head's Monday.** The card shows this week against last, recurring issue types, areas, the summary with citations, priorities to investigate and what is still uncertain. Two clicks reach the original post and its publisher.

**A takedown.** A person asks for a post to be removed. An administrator erases it by URL with the request number as the reason. It is gone from search, maps, alerts and summaries, the next feed run does not bring it back, and the register records who, when and why.

**A source outage.** A feed starts refusing. Its run shows `partial`, its Details page shows the HTTP status and the next try, it backs off instead of hammering, an alert explains that coverage may be reduced, and every other source carries on.

---

## 8. Security, privacy and responsible AI

`docs/SECURITY.md` lists each control and the test behind it, with known gaps. `docs/PRIVACY.md` covers what is collected, access, retention, deletion, safeguards and open legal questions. `docs/DEPLOYMENT.md` lists exactly what leaves the deployment boundary: requests to configured sources, map tiles unless disabled, and alert notifications if configured.

Open for RMC: the DPDP review, the retention period, source terms per platform, an independent security test, and encryption at rest in the production deployment.

---

## 9. API

Seventy-one operations, each with a declared permission. `docs/API.md` is generated from the code and `docs/openapi.json` holds the schemas; interactive docs are at `/api/docs` outside production.

---

## 10. Operations

```
.venv/bin/python -m civic init | seed | ingest [source] | backfill [months] | analyze [n] | reanalyze [stale|rules|all|synthetic|<source>] [n] | recluster
                       | alerts | emerging | summaries [days] | report [period] | eval | status | kpis | backup | restore-drill | purge | create-admin <name> | serve
scripts/start.sh | scripts/stop.sh        # detached API with a pid file
```

The API process runs the scheduler (`docs/RUNBOOK.md`). A nightly backup is taken, and a restore drill proves it restores into a throw-away database. Logs are rotated JSON; `/api/metrics` serves Prometheus; Administration shows job status and the PRD's indicators. `docs/DEPLOYMENT.md` covers the single-machine and container installs and every setting.

---

## 11. Evaluation

`python -m civic eval` scores the analysed records of each label set and stores the result in the database, `eval/latest.json` and `eval/REPORT.md`. `scripts/eval.py` documents the scoring rules. `eval/BENCHMARK.md` compares candidate models.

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
| first person | 3 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 1.00 |
| multi issue | 18 | 0.48 / 0.56 | 0.49 / 0.94 | 1.00 / 1.00 | 0.83 | 1.00 | 1.00 |
| near duplicate | 18 | 1.00 / 1.00 | 0.47 / 0.89 | 0.58 / 0.89 | 1.00 | 1.00 | 1.00 |
| negation | 9 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | 1.00 |
| news report | 16 | 1.00 / 1.00 | 0.29 / 0.75 | 1.00 / 1.00 | 1.00 | 1.00 | 1.00 |
| question | 20 | 0.89 / 0.90 | 0.65 / 0.93 | 0.49 / 0.94 | 1.00 | 1.00 | 1.00 |
| sarcasm | 19 | 0.84 / 0.89 | 1.00 / 1.00 | 0.29 / 0.79 | 0.79 | 1.00 | 0.93 |

Gates on this set: category macro-F1 0.92 against 0.80 (pass); sentiment macro-F1 0.89 against 0.75 (pass). Sentiment is scored on civic records with a definite gold label; the strict five-label figure, which also counts the three posts whose gold label is 'uncertain', is 0.71. Accuracy is shown beside macro-F1 because macro-F1 on 240 posts is dominated by its rarest classes.
Multi-issue posts: a second gold service was found in 13 of 18. Translated pairs: 18 of 18 posts share a cluster with their partner; 3 other posts were merged wrongly. Location precision 0.9799 over 199 sub-city assignments. Complaint-versus-other macro-F1 0.943.


**Deployment status.** Restricted to a human-reviewed pilot (PRD 14.1): no reviewer-labelled, representative Rajkot set exists yet. Create one in the Annotation page.
<!-- EVAL:END -->

---

## 12. Pilot scope and what grows with RMC

- **Sources.** Running today: news aggregators and newsrooms in three languages, Reddit, YouTube channels, Telegram previews, Mastodon. Built and waiting for credentials: Bluesky, YouTube comments, X. Waiting for an arrangement: RMC's complaint export. These first-person sources are where most complaints live, so they matter more than anything else on this list (`docs/SOURCE_FEASIBILITY.md`).
- **Evaluation of record.** The Annotation page is ready for reviewers; the deployment stays restricted to a reviewed pilot until they have labelled a representative set.
- **Geography.** Locality-level attribution works on approximate points; uploading RMC's ward boundaries adds polygons and ward totals without a code change.
- **Trends.** Baselines strengthen with every week of data. Alerts on short history say so and are marked down.
- **Production footing.** A dedicated encrypted database, off-site backups, RMC's identity provider if required, and an independent security test.

---

## 13. Roadmap

1. RMC user acceptance testing with the script in `docs/UAT.md`.
2. A reviewer-labelled Rajkot set of 500 or more records, with a fifth labelled twice. Re-run the per-language tables; the prompt-version mechanism makes each refinement cycle short.
3. RMC's complaint export on a schedule; X and YouTube comments under RMC's credentials.
4. Official ward boundaries; department-by-ward views.
5. Fine-tuned classifiers for the highest-volume facets, evaluated per language against the decider before replacing a tier.
6. Image-based evidence, once lawful access and validation exist.
7. Integration with RMC's complaint system and service-resolution analytics, per PRD section 21.

---

## 14. Deliverables against the PRD

`docs/TRACEABILITY.md` maps every requirement to code, test and status.

| PRD deliverable (section 19) | Where |
|---|---|
| Functional web dashboard | `web/`, served at `/` |
| Configurable, authorised ingestion pipeline | `civic/ingest.py`, Administration |
| Multilingual processing and classification | `civic/nlp.py`, `civic/taxonomy.py` |
| Sentiment and intent analysis | Decider questions in `civic/nlp.py` |
| Geographic analysis with uncertainty | Gazetteer, `record_locations`, `civic/geoutil.py`, Geographic Intelligence |
| Trend detection and configurable alerts | `civic/analytics.py`, `civic/emerging.py`, Alerts Center, Trends & Emerging |
| Department reports and exports | `civic/reports.py`, CSV and PDF |
| Reviewer workflow | Record drawer, verification queue, `reviews` |
| RBAC and audit logging | `civic/auth.py`, hash-chained `audit_log` |
| Documented schema and API | `docs/SCHEMA.md`, `docs/API.md`, `docs/openapi.json` |
| Model evaluation with per-language results | `civic/evaluation.py`, `eval/REPORT.md`, `eval/BENCHMARK.md` |
| Deployment guide, configuration, runbook | `docs/DEPLOYMENT.md`, `docs/RUNBOOK.md`, `Dockerfile`, `docker-compose.yml`, `deploy/` |
| Privacy, security, retention documentation | `docs/PRIVACY.md`, `docs/SECURITY.md` |
| Pilot evaluation with limitations | `docs/PILOT_REPORT.md` (stakeholder feedback section awaits UAT), `eval/NFR.md` |

Definition of done (section 20): sources configured and ingested; records stored, deduplicated and traceable; language, category, sentiment and intent on every analysed record; geography with uncertainty; filterable evidence; department trends and summaries; configurable, audited alerts; reports and exports; access, retention and audit exercised by automated tests. The two items that remain are RMC's by design: the independent security test and user acceptance, for which `docs/UAT.md` is ready.
