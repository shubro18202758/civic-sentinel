# PRD traceability

Every PRD requirement, where it lives and how it was checked. Written for the reviewer closing out PS000158. Status words:

- **Met**: built and covered by an automated test or a measurement.
- **Built, awaiting RMC**: the software is ready, and proving it needs RMC's people, data or credentials.
- **RMC**: not something software can complete.

## Functional requirements

| Req | Requirement | Where | Evidence | Status |
|---|---|---|---|---|
| FR-01 | Ingest from authorised sources; store source id, publication and ingestion time, link, language metadata | `civic/ingest.py`, `records` | `tests/test_ingest.py` | Met |
| FR-01 | Scheduled and incremental ingestion | Scheduler; conditional GET; stable ids | `test_conditional_get_uses_validators` | Met |
| FR-01 | Rate limits, API failures, expired credentials, outages | `FetchContext`: retry, Retry-After, per-feed cooldown | `test_rate_limit...`, `test_transient...`, `test_bluesky_expired...` | Met |
| FR-01 | Failures tracked; health shown to administrators | `source_runs.detail`, `source_feed_state`, Administration, `source_failure` alert | `test_all_feeds_refused...` | Met |
| FR-01 | Deduplicate by stable id and content fingerprint; copies and same-incident reports count once | `insert_items`, embedding clusters, decider check | `test_acceptance...`, `test_copies_analysed...`, `test_reports_of_one_incident...`; `eval/REPORT.md` for the labelled pairs | Met |
| FR-01 | Respect terms, restrictions, deletions | Honest User-Agent, no bypass; erasure with tombstones | `test_erasure...`; terms: `SOURCE_FEASIBILITY.md` | Built, awaiting RMC (legal check per source) |
| FR-01 | Acceptance: test source configured, ingested, duplicates handled, failures logged and recoverable | | `test_acceptance_configure_ingest_dedupe_and_recover` | Met |
| FR-02 | Normalise; preserve original where permitted | `redact` for storage, `normalize` for models | `test_stored_text_keeps_the_original...` | Met |
| FR-02 | Scripts, romanised, code-mixed, URLs, mentions, hashtags, emojis, repeats | `script_of`, `refine_language`, `expand_hashtags` | `tests/test_units.py`, `eval/REPORT.md` | Met |
| FR-02 | Allow unknown, mixed or low-confidence language | `unknown` below 0.40; low-confidence mark; review reason | `test_low_language_confidence...` | Met |
| FR-03 | Configurable categories | `civic/taxonomy.py`, Administration | `test_taxonomy_validation`, `test_department_mapping...` | Met |
| FR-03 | Primary, secondary categories, issue type, confidence | Decider questions; `analyses` | `scripts/smoke_live.py`, `eval/REPORT.md` | Met |
| FR-03 | Tell complaint, suggestion, information, news and discussion apart | Intent plus kind of text (`content_type`) | `eval/REPORT.md`: complaint F1, kind-of-text accuracy | Met |
| FR-03 | Multiple labels | Secondary category counts for both departments | `test_secondary_category...` | Met |
| FR-04 | Sentiment and intent, separately, in context | Decider; sentiment target | `eval/REPORT.md` by content type | Met |
| FR-04 | Show confidence; permit correction | Explorer and drawer; review form | `test_correction_overrides...`, `scripts/ui_check.py` | Met |
| FR-05 | Ward, neighbourhood, road, landmark, by metadata, mention, landmark, human mapping | Gazetteer, `record_locations`, metadata column, review | `test_upload_csv_with_location_metadata...`, `test_location_confirm_reject_and_add` | Met |
| FR-05 | Distinguish stated, inferred, unknown; no false precision | `location_method`; centroids only; city-only not "located" | `test_city_only_posts...` | Met |
| FR-05 | Coverage and uncertainty visible | Coverage card, method counts, caveats | `scripts/ui_check.py` | Met |
| FR-05 | Official ward geography | GeoJSON upload, point-in-polygon, ward table | `test_ward_upload...` | Built, awaiting RMC (the map) |
| FR-06 | Compare with previous period; unusual volume; recurring by service or area; negative share | `civic/analytics.py` rules | `tests/test_alerts.py` | Met |
| FR-06 | Increases across several sources | `multi_source_rise` | `test_rise_across_multiple_sources` | Met |
| FR-06 | Rank emerging issues by transparent indicators | Score and formula on the page | `tests/test_units.py`, `test_emerging_topic...` | Met |
| FR-06 | Account for source activity, duplicates, ingestion spikes, low volume | Activity scaling, cluster counts, new-source and single-source flags, active-window baselines, minimum samples | `test_activity_rise...`, `test_duplicates...`, `test_low_volume...`, `test_thin_history...` | Met |
| FR-07 | Totals, categories, sentiment, intent, language, trends, geography, alerts, searchable table, evidence | Overview, Explorer | `scripts/ui_check.py` | Met |
| FR-07 | Filters: date range, source, language, category, sentiment, intent, area, review status | `_filters`, Explorer | `test_date_range_filters`, `scripts/ui_check.py` | Met |
| FR-08 | Configurable category to department mapping | Taxonomy | `test_department_mapping...` | Met |
| FR-08 | Volume, recurring types, change, areas, representative records, uncertain findings, priorities | `department_stats` | `tests/test_alerts.py`, `scripts/ui_check.py` | Met |
| FR-08 | Grounded summaries with references; say when the sample is thin | Claims schema, citation verification, insufficient rule | `test_grounded_summary...`, `test_summary_refuses...`, `scripts/smoke_live.py` | Met |
| FR-09 | Configurable alerts: volume, sustained negative, locality, emerging, source failure | Seven alert kinds, plus an editable detection rule behind emerging topics; rule editor | `tests/test_alerts.py` | Met |
| FR-09 | Condition, window, category or area, evidence, confidence | `alerts` | `test_volume_spike_fires...` | Met |
| FR-09 | Dashboard first; email or other channels | `civic/notify.py` | `test_webhook_delivery...`; email not exercised against a real mail server | Met for webhook; email awaits an SMTP server |
| FR-10 | Daily, weekly, monthly, configurable periods | Scheduled jobs; custom range | `test_custom_period...`; schedule confirmed registered at start | Met |
| FR-10 | Executive summary, departments, trends, emerging and recurring, geography, evidence, coverage, investigations | `civic/reports.py` | `test_report_has_every_required_section...` | Met |
| FR-10 | CSV exports; PDF | Records, alerts, departments, topics, corrections; Markdown, HTML, PDF | `test_exports...`, `test_downloads...` | Met |
| FR-11 | Mark relevant, irrelevant, needs verification | Review form | `tests/test_review.py` | Met |
| FR-11 | Correct categories and sentiment; confirm or reject location; flag duplicate, misleading, low quality; note and time | Review, location and cluster endpoints | `tests/test_review.py` | Met |
| FR-11 | Auditable, usable for evaluation, no silent overwrite | `reviews`, audit, corrections export, reviewer agreement | `test_correction_overrides...` | Met |
| FR-12 | Users, roles, sources, audit, retention | Administration | `tests/test_authz.py`, `test_retention...`, `scripts/ui_check.py` | Met |
| FR-12 | Log admin actions, exports, corrections, permission and alert changes | `db.audit`, hash chain | `test_user_changes...`, `test_rule_configuration...`, `test_audit_chain...` | Met |

## AI, data and architecture

| Sec | Requirement | Where | Status |
|---|---|---|---|
| 8.2 | Each AI component | Decider, generator, gazetteer, embeddings, baselines | Met. Decider and generator replace the proposed fine-tuned transformers: they give calibrated probabilities without a labelled training set (`SYSTEM.md`, section 5.2) |
| 8.3 | Benchmark candidates on labelled data | `scripts/benchmark.py`, `eval/BENCHMARK.md` | Met on the labelled synthetic set and AI-annotated real records |
| 8.3 | Evaluation data covering languages, romanised, code-mixed, sarcasm, negation, news, ambiguity, multi-issue, duplicates | `data/demo_posts.jsonl`, `eval/REPORT.md` | Met synthetically |
| 8.3 | A manually labelled set representative of Rajkot | Annotation page; `civic/annotation.py` | Built, awaiting RMC (reviewers) |
| 9.1 | Record structure | `records`, `analyses`, CSV header | Met: `test_exports...` checks each field |
| 9.2 | Evidence and labels separate; minimal data; retention at record and source level; model versions | Schema; `SCHEMA.md` | Met |
| 9.3 | Source feasibility assessment | `SOURCE_FEASIBILITY.md` | Met; terms need RMC's counsel |
| 10 | Architecture layers | `SYSTEM.md` section 5 | Met. Plain JavaScript instead of React, and pgvector instead of PostGIS, both explained there; ward logic works without PostGIS |
| 10.2 | Failure paths: lost items, leaked secrets, misleading figures | `tests/test_hardening.py` covers each one an independent review found | Met |
| 10.2 | Docker, structured logs, metrics | `Dockerfile`, `civic/logging_setup.py`, `/api/metrics` | Met; compose stack with a real certificate not yet exercised |
| 10.3 | Document what leaves the boundary | `DEPLOYMENT.md` | Met |

## Non-functional targets

| Target | Measured | Status |
|---|---|---|
| Dashboard p95 under 3 s | See `eval/NFR.md` | See `eval/NFR.md` |
| Freshness p95 under 15 min | Live indicator, `eval/NFR.md` | See `eval/NFR.md` |
| 99% processing reliability | Live indicator | See `PILOT_REPORT.md` |
| 99% availability | Heartbeats from 7 Nov 2026 | Needs a month of operation |
| Role-based authorisation everywhere | `test_every_route_declares_a_permission`, anonymous and role matrix | Met |
| Traceable evidence, time, model version, review history | Record drawer; `trace_evidence` audit | Met |
| Separate language results | `eval/REPORT.md` | Met |
| Backup, restore, recovery procedures | `RUNBOOK.md`; drill run on real data | Met; off-site copy is a deployment step |
| Responsive, readable, keyboard-accessible | `scripts/ui_check.py`: phone width, keyboard flows, axe-core WCAG 2.1 AA on every page | Met for what automated rules can see; no user with assistive technology has tested it |
| Capacity against a peak scenario | `eval/NFR.md` | Met on the documented workload; RMC to agree its own |

## Privacy, security and safeguards

| Sec | Requirement | Status |
|---|---|---|
| 12.1 | Minimal data, retention, deletion process, restricted access | Met in software (`PRIVACY.md`); RMC decides period and owner |
| 12.2 | RBAC, least privilege, logging, recovery | Met (`SECURITY.md`) |
| 12.2 | Encrypted traffic and storage; secret management | TLS proxy and secrets by environment are provided; encryption at rest is a deployment step |
| 12.2 | Vulnerability assessment and security testing | Automated tests and dependency audit done; independent test: **RMC** |
| 12.3 | Each safeguard | Met (`PRIVACY.md` table) |
| 12.4 | DPDP review | **RMC** |

## Dashboard, metrics, deliverables

| Sec | Requirement | Where | Status |
|---|---|---|---|
| 13.1 | Overview contents, time range and denominator, synthetic data labelled | Overview; live-only default | Met |
| 13.2 | Seven pages | Those seven, plus Trends & Emerging and Annotation | Met |
| 14 | Performance metrics | `civic/metrics.py`, Administration | Computed; those needing analysts are empty until they work in it |
| 14.1 | Category macro-F1 at least 0.80, sentiment at least 0.75, on a representative held-out set | `eval/REPORT.md` | Reported on the synthetic set and AI-annotated real records. A reviewer-labelled set is the gate the PRD names: **restricted to a reviewed pilot until then**, as 14.1 allows |
| 19 | Dashboard, ingestion, NLP, sentiment and intent, geography, trends and alerts, reports and exports, reviewer workflow, RBAC and audit | This repository | Met |
| 19 | Schema and API documentation | `SCHEMA.md`, `API.md`, `openapi.json` | Met |
| 19 | Evaluation report | `eval/REPORT.md`, `eval/BENCHMARK.md` | Met |
| 19 | Deployment guide, configuration, runbook | `DEPLOYMENT.md`, `RUNBOOK.md` | Met |
| 19 | Privacy, security, retention documents | `PRIVACY.md`, `SECURITY.md` | Met |
| 19 | Pilot evaluation report | `PILOT_REPORT.md` | Written; stakeholder feedback section awaits UAT |

## Definition of done (PRD section 20)

| Item | Status |
|---|---|
| Authorised sources configured and ingested reliably | Met |
| Records stored, deduplicated, traceable | Met |
| Language, category, sentiment, intent available | Met |
| Geography with appropriate uncertainty | Met |
| Filter records and inspect evidence | Met |
| Department trends and summaries | Met |
| Alerts configured, generated, audited | Met |
| Reports and exports | Met |
| Role access, retention, audit pass testing | Automated tests pass; independent test: **RMC** |
| Evaluation meets gates, or deployment restricted to a reviewed pilot | The second branch applies: restricted to a reviewed pilot |
| RMC completes UAT and approves handover | **RMC**: script ready in `UAT.md` |
