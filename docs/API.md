# API

All routes except `/api/auth/login` and `/api/health` need `Authorization: Bearer <token>` (POST `/api/auth/login` with `{username, password}`).
Roles rank admin > municipal_admin > analyst > department_user > viewer; the minimum role is enforced on the server for every route. Department users
see only their department's categories in records, departments and emerging topics. Every POST/PUT is written to the audit log.

| Method | Path | Minimum role | Notes |
|---|---|---|---|
| POST | `/api/auth/login` | public | login |
| GET | `/api/health` | public | model readiness, prompt version, stale analyses, backlog, running jobs (no auth) |
| GET | `/api/overview` | any role | overview |
| GET | `/api/records` | any role | records |
| GET | `/api/records/{rid}` | any role | record |
| POST | `/api/records/{rid}/review` | analyst | review |
| GET | `/api/geo` | any role | geo |
| GET | `/api/gazetteer` | any role | gazetteer |
| GET | `/api/emerging` | any role | active emerging topics (phrase bursts + new topics) with evidence; department users see their categories only |
| GET | `/api/trends` | any role | daily category series, weekly negative share and complaints, hour/weekday profile, this-week-vs-baseline table |
| GET | `/api/departments` | any role | departments |
| POST | `/api/departments/{name}/summarize` | analyst | summarize |
| GET | `/api/alerts` | any role | alerts |
| POST | `/api/alerts/{aid}/status` | analyst | alert status |
| GET | `/api/alert-rules` | any role | alert rules |
| PUT | `/api/alert-rules/{rid}` | admin | put rule |
| GET | `/api/reports` | any role | reports |
| GET | `/api/reports/{rid}` | any role | report |
| POST | `/api/reports/generate` | analyst | gen report |
| GET | `/api/export/records.csv` | analyst | export csv |
| GET | `/api/sources` | any role | list sources with run health | POST adds a feed source {id,name,kind,config:{type:'rss',feeds:[{url,lang,must_match}]}} |
| POST | `/api/sources` | admin | list sources with run health | POST adds a feed source {id,name,kind,config:{type:'rss',feeds:[{url,lang,must_match}]}} |
| PUT | `/api/sources/{sid}` | admin | enable/disable, rename or reconfigure a source |
| POST | `/api/sources/{sid}/run` | admin | run source |
| POST | `/api/sources/csv/upload` | admin | upload |
| GET | `/api/admin/users` | admin | users |
| POST | `/api/admin/users` | admin | new user |
| GET | `/api/admin/audit` | municipal_admin | audit |
| GET | `/api/admin/retention` | admin | retention |
| PUT | `/api/admin/retention` | admin | put retention |
| GET | `/api/eval` | any role | evaluation |
| POST | `/api/admin/reanalyze` | admin | re-label records in the background: scope stale | all | synthetic | <source id> |
| POST | `/api/pipeline/run` | admin | run selected steps: ingest, analyze, trends/alerts/emerging, summaries |
| GET | `/api/search` | any role | search |
| GET | `/` | public | index |

## Shapes worth knowing

- `GET /api/records` filters: `q, category, sentiment, intent, language, source, area, review_status, relevant, days, page, size`; returns `{items, total, page, size}`. Each item carries every prediction with its probability, `locations[]` with `method` (explicit | inferred) and `confidence`, `review_status` and `corrected`.
- `POST /api/records/{id}/review` body: `{review_status, primary_category?, sentiment?, intent?, location_confirmed?, note}`; originals are never overwritten.
- `GET /api/emerging` item: `{kind: phrase_burst | novel_cluster, title, what_is_new, score, n, observed, expected, categories[], areas[{name,n}], languages[], evidence_ids[], samples[{id,text}], first_seen, window_hours, baseline_days, department}`.
- `GET /api/trends` returns `{dates[], daily{category: counts[]}, weeks[], weekly{category: [{n, neg, complaints}]}, hours[24], weekdays[7], baseline[{category, department, current_7d, baseline_weekly_avg, delta_pct, negative_share, prev_negative_share}]}`.
- `GET /api/eval` returns the latest evaluation: per-slice accuracy and macro-F1, gates, confusion matrices and `reviewer_agreement` from the live review workflow.
- `GET /api/export/records.csv` accepts the explorer filters; analysts and above; the export is audited with its row count.
