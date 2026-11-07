# API reference

Generated from the code by `scripts/gen_docs.py`; `docs/openapi.json` has the full request and response schemas.

Send `Authorization: Bearer <token>` (from `POST /api/auth/login`) on everything except the three public routes. The server enforces the permission on every route; `tests/test_authz.py` walks this route table and fails if a route has none.

Roles: **V** viewer, **D** department user (scoped to their department's categories everywhere), **An** analyst, **M** municipal administrator, **Ad** system administrator.

Analytic routes accept `days=N` or `date_from=YYYY-MM-DD&date_to=YYYY-MM-DD` and `data=live|all|synthetic` (default `live`; synthetic records never enter live figures).

71 operations.

| Method | Path | Roles | What it does |
|---|---|---|---|
| PUT | `/api/admin/analytics-scope` | Ad | Whether background alerts, topics and summaries include the demo set. Off by default; meant for demonstrations only. |
| GET | `/api/admin/audit` | M, Ad | The audit log, newest first, filterable by actor, action and date. |
| GET | `/api/admin/audit.csv` | M, Ad | The audit log as CSV (itself audited). |
| GET | `/api/admin/audit/verify` | M, Ad | Walks the audit log's hash chain and reports the first entry that was altered or removed, if any. |
| GET | `/api/admin/backups` | Ad | Backups on disk and the results of the last backup and restore drill. |
| POST | `/api/admin/backups/drill` | Ad | Restore the latest backup into a throw-away database, compare row counts and drop it. The live database is not touched. |
| POST | `/api/admin/backups/run` | Ad | Take a backup now. |
| GET | `/api/admin/deletions` | Ad | The register of data-subject, source-terms and retention deletions. |
| POST | `/api/admin/deletions` | Ad | Erase records by id, by source URL, or a whole source (repeat the source id in `confirm`). Hashes alone remain, so erased items cannot return. |
| GET | `/api/admin/kpis` | M, Ad | The PRD section 14 indicators computed from live data: alert precision, traceability, freshness, correction rate, adoption, reliability. |
| GET | `/api/admin/latency` | M, Ad | Recent p50 and p95 latency per route. |
| GET | `/api/admin/notifications` | M, Ad | Webhook and email delivery settings, and recent deliveries. |
| PUT | `/api/admin/notifications` | M, Ad | Configure delivery: a webhook and/or addresses, minimum severity and alert kinds. |
| POST | `/api/admin/notifications/test` | M, Ad | Send a test message through the configured channels. |
| POST | `/api/admin/reanalyze` | Ad | Re-label records in the background: stale, rules, all, synthetic or a source id. Reviewer decisions are kept. |
| GET | `/api/admin/retention` | Ad | The default retention period, per-source overrides and purge history. |
| PUT | `/api/admin/retention` | Ad | Set the default retention period. Records of sources with their own period keep it. |
| GET | `/api/admin/settings` | Ad | Current operating settings the Administration page shows. |
| DELETE | `/api/admin/taxonomy` | Ad | Return to the shipped taxonomy. |
| PUT | `/api/admin/taxonomy` | Ad | Replace categories, issue types and the category-to-department mapping. New labels mark existing analyses stale for re-analysis. |
| GET | `/api/admin/users` | Ad | Accounts, roles, departments and last sign-in. |
| POST | `/api/admin/users` | Ad | Create an account. The person must choose their own password at first sign-in. |
| PUT | `/api/admin/users/{username}` | Ad | Change a role or department, disable an account, or reset a password. The last active administrator cannot be removed. |
| POST | `/api/admin/wards` | Ad | Upload the official ward boundaries as GeoJSON: maps gain polygons and each locality its ward. |
| GET | `/api/alert-rules` | V, D, An, M, Ad | The alert rules and their thresholds, readable by everyone so each alert can be understood. |
| PUT | `/api/alert-rules/{rid}` | M, Ad | Change a rule's thresholds or switch it off; every change is audited with the old and new values. |
| GET | `/api/alerts` | V, D, An, M, Ad | Alerts with condition, window, category or area, metrics, confidence, flags and evidence ids. |
| POST | `/api/alerts/{aid}/status` | An, M, Ad | Acknowledge, resolve, dismiss or reopen an alert; the verdict feeds the alert-precision metric. |
| GET | `/api/annotation/sets` | An, Ad | Labelling sets and how far each has got. |
| POST | `/api/annotation/sets` | An, Ad | Draw a stratified sample of real records to label blind; the set becomes part of the evaluation. |
| GET | `/api/annotation/sets/{name}/next` | An, Ad | The next record for this annotator: text and provenance only, never a model answer. |
| GET | `/api/annotation/sets/{name}/report` | An, Ad | Progress, chance-corrected agreement between annotators, and the model scored against this set. |
| POST | `/api/annotation/sets/{name}/{record_id}` | An, Ad | Store one annotator's labels for one record. |
| POST | `/api/auth/change-password` | any signed-in user | Change your own password. Existing sessions end, so sign in again afterwards. |
| POST | `/api/auth/login` | public | Sign in. Failed attempts are audited, lock the account after five tries and throttle the address. |
| POST | `/api/clusters/{cluster}/review` | An, Ad | Apply one decision to every copy in a near-duplicate cluster, for example to mark a coordinated burst for verification. |
| GET | `/api/departments` | V, D, An, M, Ad | Per-department volume, change, issue types, areas, uncertain findings, grounded summary and priorities. |
| POST | `/api/departments/{name}/summarize` | An, M, Ad | Regenerate one department's grounded summary now. |
| GET | `/api/emerging` | V, D, An, M, Ad | Emerging topics with the numbers and record ids behind them, ranked by a score shown on the page. |
| GET | `/api/eval` | An, M, Ad | The latest evaluation: per-language and per-content-type results, gates, confusion matrices and reviewer agreement. |
| GET | `/api/export/alerts.csv` | D, An, M, Ad | Alerts as CSV, within the role's scope (audited). |
| GET | `/api/export/corrections.csv` | An, Ad | Reviewer decisions next to the model's labels: the raw material for evaluation and future model improvement (audited). |
| GET | `/api/export/departments.csv` | D, An, M, Ad | Department table as CSV for a window, within the role's scope (audited). |
| GET | `/api/export/emerging.csv` | D, An, M, Ad | Emerging topics as CSV, within the role's scope (audited). |
| GET | `/api/export/records.csv` | D, An, M, Ad | Records with the PRD 9.1 fields, same filters as the explorer, within the role's scope (audited with row count and filters). |
| GET | `/api/gazetteer` | V, D, An, M, Ad | The geographic directory locations are resolved against. |
| GET | `/api/geo` | V, D, An, M, Ad | Located reports per place and ward, the coverage behind them and any uploaded ward polygons. |
| GET | `/api/health` | public | Liveness for anyone; model, backlog and job detail for a signed-in user. |
| GET | `/api/me` | any signed-in user | The signed-in user and what their role permits; the dashboard shows only what the server would allow. |
| GET | `/api/meta` | public | Public page settings: product name, whether demo accounts exist, map tiles. No data. |
| GET | `/api/metrics` | Ad, or metrics token | Prometheus metrics, for an administrator's session or the bearer in CIVIC_METRICS_TOKEN. |
| GET | `/api/overview` | V, D, An, M, Ad | Citywide numbers for a window, each with its denominator. Department users get their department's. |
| POST | `/api/pipeline/run` | Ad | Run selected pipeline steps now, in order, in the background. |
| GET | `/api/records` | D, An, M, Ad | Searchable, filterable record table with every prediction and its probability. Department users see their categories only. |
| GET | `/api/records/{rid}` | D, An, M, Ad | One record: full text, predictions, locations with review state, provenance, similar records, review history. |
| POST | `/api/records/{rid}/locations` | An, Ad | Confirm or reject a location association, or add one from the directory. A rejected place leaves every map and count. |
| POST | `/api/records/{rid}/review` | An, Ad | Mark a finding and correct its labels. Originals stay; the correction overrides in every count and is measured against the model. |
| GET | `/api/reports` | V, D, An, M, Ad | Stored reports: scheduled daily, weekly and monthly runs, and ones generated on demand. |
| GET | `/api/reports-comparison` | V, D, An, M, Ad | Headline numbers of stored reports side by side, for historical comparison. These are citywide, so a department user gets none. |
| POST | `/api/reports/generate` | An, M, Ad | Generate a report now for a standard period or a custom date range. |
| GET | `/api/reports/{rid}` | V, D, An, M, Ad | One report as Markdown, cut to what the role may read. |
| GET | `/api/reports/{rid}/download` | V, D, An, M, Ad | Download a report as Markdown, HTML or PDF (audited). |
| GET | `/api/search` | D, An, M, Ad | Meaning-based retrieval across languages, within what the role may read. |
| GET | `/api/sources` | V, D, An, M, Ad | Sources and their health. Configuration and error detail are for administrators. |
| POST | `/api/sources` | Ad | Add a source without code: any RSS/Atom feed list, news query set, Mastodon tags or Telegram channels. |
| POST | `/api/sources/csv/upload` | Ad | Upload an approved CSV or JSONL dataset. A location or ward column becomes source metadata for geographic attribution. |
| PUT | `/api/sources/{sid}` | Ad | Enable, disable, rename or reconfigure a source, or set its own retention period (which re-stamps its records' expiry). |
| POST | `/api/sources/{sid}/run` | Ad | Run one connector now and queue what it brought in for analysis. |
| GET | `/api/sources/{sid}/runs` | Ad | Recent runs of a source with the outcome of each feed, and the back-off state of each feed. |
| GET | `/api/taxonomy` | V, D, An, M, Ad | Civic categories, issue types, departments and the fixed label sets used across the system. |
| GET | `/api/trends` | V, D, An, M, Ad | Daily category series, weekly negative share and complaints, posting profile, this week against the baseline. |

## Permissions

| Permission | Roles |
|---|---|
| `admin` | admin |
| `alerts.configure` | municipal_admin, admin |
| `alerts.triage` | analyst, municipal_admin, admin |
| `annotate` | analyst, admin |
| `audit.read` | municipal_admin, admin |
| `dashboards` | viewer, department_user, analyst, municipal_admin, admin |
| `evaluation.read` | analyst, municipal_admin, admin |
| `export` | department_user, analyst, municipal_admin, admin |
| `kpis.read` | municipal_admin, admin |
| `records.read` | department_user, analyst, municipal_admin, admin |
| `reports.generate` | analyst, municipal_admin, admin |
| `reports.read` | viewer, department_user, analyst, municipal_admin, admin |
| `review` | analyst, admin |
| `summaries.generate` | analyst, municipal_admin, admin |

## Shapes worth knowing

- `GET /api/records` filters: `q, category, issue_type, content_type, sentiment, intent, language, source, area, review_status, flag, relevant, max_confidence, cluster, duplicates, ids, sort (newest|oldest|least_confident|most_severe), page, size`. Each item carries every prediction with its probability, the reviewer's corrections in `corrected`, the values to display in `effective`, `locations[]` with `method`, and `review_reasons[]`.
- `POST /api/records/{id}/review` body: `{review_status, primary_category?, issue_type?, sentiment?, intent?, language?, flags?, note}`. Originals are never overwritten.
- `POST /api/records/{id}/locations` body: `{entity_id, action: confirm|reject|add, note}`.
- `GET /api/alerts` item: `{kind, severity, status, title, condition, window_from, window_to, category, area, department, metrics{observed, baseline, expected, zscore, n, sources}, confidence, flags[], occurrences, evidence_ids[], notes[]}`.
- `GET /api/emerging` item: `{kind: phrase_burst|novel_cluster, title, what_is_new, score, n, observed, expected, categories[], areas[{name,n}], languages[], evidence_ids[], samples[{id,text}], first_seen, window_hours, baseline_days, department}`. `samples` is empty for roles without `records.read`.
- `POST /api/reports/generate` body: `{period: daily|weekly|monthly}` or `{date_from, date_to}`, plus `data`. `GET /api/reports/{id}/download?format=md|html|pdf`.
- `POST /api/admin/deletions` body: `{kind: record|url|source, reference, reason, confirm?}`.
- `PUT /api/admin/taxonomy` body: `{categories{id: description}, issue_types{category: {id: description}}, departments{name: [category ids]}}`.
