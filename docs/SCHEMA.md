# Database schema

Generated from the live catalog by `scripts/gen_docs.py`. Source of truth: `civic/schema.sql` (idempotent; an existing pilot database upgrades in place on start). Data migrations are in `civic/db.py`.

Source evidence (`records`), derived labels (`analyses`) and human judgement (`reviews`, `record_review_state`, `record_locations.status`) are separate tables, as PRD 9.2 requires.

## sources

Connector configuration and current health.

| Column | Type | Null | Default |
|---|---|---|---|
| id | text | no |  |
| name | text | no |  |
| kind | text | no |  |
| enabled | boolean | no | true |
| config | jsonb | no | '{}' |
| note | text | yes | '' |
| last_run | timestamp with time zone | yes |  |
| last_status | text | yes |  |
| last_count | integer | yes | 0 |
| last_error | text | yes |  |

## source_runs

One row per connector run, with per-feed outcomes in `detail`.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('source_runs_id_seq') |
| source_id | text | yes |  |
| started_at | timestamp with time zone | no | now() |
| finished_at | timestamp with time zone | yes |  |
| status | text | yes |  |
| fetched | integer | yes | 0 |
| inserted | integer | yes | 0 |
| duplicates | integer | yes | 0 |
| error | text | yes |  |
| detail | jsonb | no | '{}' |

## source_feed_state

Conditional-GET validators and back-off per feed URL.

| Column | Type | Null | Default |
|---|---|---|---|
| source_id | text | no |  |
| url | text | no |  |
| etag | text | yes |  |
| last_modified | text | yes |  |
| last_ok | timestamp with time zone | yes |  |
| last_status | text | yes |  |
| last_error | text | yes |  |
| consecutive_failures | integer | no | 0 |
| next_allowed_at | timestamp with time zone | yes |  |

## records

Source evidence: original text with handles redacted, provenance, retention expiry. Never overwritten by analysis or review.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('records_id_seq') |
| source_id | text | no |  |
| source_record_id | text | no |  |
| source_url | text | yes |  |
| published_at | timestamp with time zone | yes |  |
| ingested_at | timestamp with time zone | no | now() |
| content_text | text | no |  |
| content_hash | text | no |  |
| author_ref | text | yes |  |
| lang_hint | text | yes |  |
| synthetic | boolean | no | false |
| retention_expiry | timestamp with time zone | yes |  |
| deleted_at | timestamp with time zone | yes |  |
| metadata | jsonb | no | '{}' |

## analyses

Derived labels with a probability per prediction, model versions, raw model answers, embedding.

| Column | Type | Null | Default |
|---|---|---|---|
| record_id | bigint | no |  |
| analyzed_at | timestamp with time zone | no | now() |
| language | text | yes |  |
| language_p | real | yes |  |
| script | text | yes |  |
| romanized | boolean | yes |  |
| relevant | boolean | yes |  |
| relevance_p | real | yes |  |
| primary_category | text | yes |  |
| categories | jsonb | no | '[]' |
| intent | text | yes |  |
| intent_p | real | yes |  |
| sentiment | text | yes |  |
| sentiment_p | real | yes |  |
| sentiment_target | text | yes |  |
| severity | real | yes |  |
| severity_p | real | yes |  |
| summary_en | text | yes |  |
| key_phrases | jsonb | no | '[]' |
| locations | jsonb | no | '[]' |
| location_method | text | no | 'unknown' |
| is_duplicate | boolean | no | false |
| dedupe_cluster | bigint | yes |  |
| model_versions | jsonb | no | '{}' |
| raw | jsonb | no | '{}' |
| embedding | vector | yes |  |
| issue_type | text | yes |  |
| issue_type_p | real | yes |  |
| content_type | text | yes |  |
| content_type_p | real | yes |  |
| sarcasm | boolean | yes |  |
| review_reasons | jsonb | no | '[]' |
| dedupe_method | text | yes |  |

## analysis_failures

Records the pipeline could not finish, by kind (processing or infrastructure); feeds the reliability metric.

| Column | Type | Null | Default |
|---|---|---|---|
| record_id | bigint | no |  |
| attempts | integer | no | 1 |
| kind | text | no |  |
| last_error | text | yes |  |
| first_at | timestamp with time zone | no | now() |
| last_at | timestamp with time zone | no | now() |
| given_up | boolean | no | false |

## record_locations

One row per (record, place) with evidence method and review status (model, confirmed, rejected, added).

| Column | Type | Null | Default |
|---|---|---|---|
| record_id | bigint | no |  |
| entity_id | text | no |  |
| method | text | no |  |
| confidence | real | no | 0 |
| status | text | no | 'model' |
| verified_by | text | yes |  |
| verified_at | timestamp with time zone | yes |  |

## gazetteer

The geographic directory: names in three scripts, aliases, kind, representative point, ward.

| Column | Type | Null | Default |
|---|---|---|---|
| id | text | no |  |
| name | text | no |  |
| name_gu | text | yes |  |
| name_hi | text | yes |  |
| aliases | jsonb | no | '[]' |
| kind | text | no |  |
| lat | double precision | yes |  |
| lon | double precision | yes |  |
| approx | boolean | no | true |
| ward | text | yes |  |
| notes | text | yes |  |

## ward_boundaries

Optional ward polygons (GeoJSON) uploaded by an administrator.

| Column | Type | Null | Default |
|---|---|---|---|
| ward_id | text | no |  |
| name | text | no |  |
| geometry | jsonb | no |  |
| source | text | yes |  |
| loaded_at | timestamp with time zone | no | now() |

## reviews

Append-only reviewer decisions.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('reviews_id_seq') |
| record_id | bigint | yes |  |
| reviewer | text | no |  |
| review_status | text | no |  |
| changes | jsonb | no | '{}' |
| note | text | yes | '' |
| created_at | timestamp with time zone | no | now() |

## record_review_state

Current effective review status, corrections and flags.

| Column | Type | Null | Default |
|---|---|---|---|
| record_id | bigint | no |  |
| review_status | text | no | 'pending' |
| corrected | jsonb | no | '{}' |
| updated_at | timestamp with time zone | yes | now() |
| flags | jsonb | no | '[]' |

## alert_rules

Configurable rule parameters.

| Column | Type | Null | Default |
|---|---|---|---|
| id | text | no |  |
| kind | text | no |  |
| enabled | boolean | no | true |
| params | jsonb | no | '{}' |
| description | text | yes | '' |

## alerts

One row per situation, with metrics, evidence, flags, status history and how often it recurred.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('alerts_id_seq') |
| kind | text | no |  |
| severity | text | no |  |
| title | text | no |  |
| condition | text | no |  |
| window_from | timestamp with time zone | yes |  |
| window_to | timestamp with time zone | yes |  |
| category | text | yes |  |
| area | text | yes |  |
| department | text | yes |  |
| metrics | jsonb | no | '{}' |
| confidence | real | yes |  |
| evidence_ids | jsonb | no | '[]' |
| status | text | no | 'open' |
| notes | jsonb | no | '[]' |
| fingerprint | text | yes |  |
| created_at | timestamp with time zone | no | now() |
| updated_at | timestamp with time zone | no | now() |
| group_key | text | yes |  |
| first_triggered_at | timestamp with time zone | yes |  |
| last_triggered_at | timestamp with time zone | yes |  |
| occurrences | integer | no | 1 |
| flags | jsonb | no | '[]' |
| data_scope | text | no | 'live' |

## emerging_topics

Phrase bursts and novel clusters with their numbers and evidence.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('emerging_topics_id_seq') |
| fingerprint | text | yes |  |
| kind | text | no |  |
| title | text | no |  |
| score | real | no |  |
| n | integer | no |  |
| observed | integer | yes |  |
| expected | real | yes |  |
| categories | jsonb | no | '[]' |
| areas | jsonb | no | '[]' |
| languages | jsonb | no | '[]' |
| evidence_ids | jsonb | no | '[]' |
| samples | jsonb | no | '[]' |
| window_hours | integer | yes |  |
| baseline_days | integer | yes |  |
| first_seen | timestamp with time zone | yes |  |
| status | text | no | 'active' |
| computed_at | timestamp with time zone | no | now() |
| data_scope | text | no | 'live' |

## summaries

Grounded department summaries with verified citations and grounding counts.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('summaries_id_seq') |
| department | text | no |  |
| days | integer | no |  |
| text | text | no |  |
| citations | jsonb | no | '[]' |
| insufficient | boolean | no | false |
| model | text | yes |  |
| priorities | jsonb | no | '[]' |
| generated_at | timestamp with time zone | no | now() |
| grounding | jsonb | no | '{}' |
| evidence_hash | text | yes |  |
| data_scope | text | no | 'live' |
| window_from | timestamp with time zone | yes |  |
| window_to | timestamp with time zone | yes |  |

## reports

Stored reports as Markdown plus the statistics they were built from.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('reports_id_seq') |
| period | text | no |  |
| window_from | timestamp with time zone | yes |  |
| window_to | timestamp with time zone | yes |  |
| markdown | text | no |  |
| data | jsonb | no | '{}' |
| generated_at | timestamp with time zone | no | now() |
| data_scope | text | no | 'live' |
| generated_by | text | yes |  |

## users

Accounts, password hashes (PBKDF2), lockout state.

| Column | Type | Null | Default |
|---|---|---|---|
| username | text | no |  |
| password_hash | text | no |  |
| role | text | no |  |
| department | text | yes |  |
| created_at | timestamp with time zone | no | now() |
| disabled | boolean | no | false |
| must_change_password | boolean | no | false |
| password_changed_at | timestamp with time zone | no | now() |
| failed_logins | integer | no | 0 |
| locked_until | timestamp with time zone | yes |  |
| last_login | timestamp with time zone | yes |  |

## audit_log

Hash-chained record of privileged actions, logins, exports and configuration changes.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('audit_log_id_seq') |
| ts | timestamp with time zone | no | now() |
| actor | text | yes |  |
| action | text | no |  |
| target | text | yes |  |
| detail | jsonb | no | '{}' |
| prev_hash | text | yes |  |
| entry_hash | text | yes |  |

## settings

Key-value operating settings (retention, taxonomy, notifications, migrations).

| Column | Type | Null | Default |
|---|---|---|---|
| key | text | no |  |
| value | jsonb | no |  |

## evaluations

History of evaluation runs.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('evaluations_id_seq') |
| generated_at | timestamp with time zone | no | now() |
| data | jsonb | no |  |

## gold_labels

Labels used only for evaluation: authored, AI-annotated or reviewer-annotated, per set and annotator.

| Column | Type | Null | Default |
|---|---|---|---|
| record_id | bigint | no |  |
| set_name | text | no |  |
| annotator | text | no |  |
| labels | jsonb | no |  |
| created_at | timestamp with time zone | no | now() |

## annotation_sets

Labelling sets.

| Column | Type | Null | Default |
|---|---|---|---|
| name | text | no |  |
| description | text | yes | '' |
| created_by | text | yes |  |
| created_at | timestamp with time zone | no | now() |
| params | jsonb | no | '{}' |

## annotation_tasks

Records drawn into a labelling set.

| Column | Type | Null | Default |
|---|---|---|---|
| set_name | text | no |  |
| record_id | bigint | no |  |
| position | integer | no |  |

## deletion_requests

Register of data-subject, source-terms and retention deletions.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('deletion_requests_id_seq') |
| kind | text | no |  |
| reference | text | no |  |
| reason | text | yes | '' |
| requested_by | text | yes |  |
| status | text | no | 'completed' |
| affected | integer | no | 0 |
| created_at | timestamp with time zone | no | now() |

## erasure_tombstones

Hashes that stop an erased item from being re-ingested.

| Column | Type | Null | Default |
|---|---|---|---|
| hash | text | no |  |
| created_at | timestamp with time zone | no | now() |

## notifications

Delivery log for webhook and email alerts.

| Column | Type | Null | Default |
|---|---|---|---|
| id | bigint | no | nextval('notifications_id_seq') |
| alert_id | bigint | yes |  |
| channel | text | no |  |
| target | text | yes |  |
| status | text | no |  |
| error | text | yes |  |
| created_at | timestamp with time zone | no | now() |

## heartbeats

One row every five minutes the service is up; gaps are downtime.

| Column | Type | Null | Default |
|---|---|---|---|
| ts | timestamp with time zone | no | now() |
