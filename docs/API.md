# API

All routes except `/api/auth/login` and `/api/health` need `Authorization: Bearer <token>`.

| Method | Path | Handler |
|---|---|---|
| POST | `/api/auth/login` | login |
| GET | `/api/health` | health |
| GET | `/api/overview` | overview |
| GET | `/api/records` | records |
| GET | `/api/records/{rid}` | record |
| POST | `/api/records/{rid}/review` | review |
| GET | `/api/geo` | geo |
| GET | `/api/gazetteer` | gazetteer |
| GET | `/api/departments` | departments |
| POST | `/api/departments/{name}/summarize` | summarize |
| GET | `/api/alerts` | alerts |
| POST | `/api/alerts/{aid}/status` | alert_status |
| GET | `/api/alert-rules` | alert_rules |
| PUT | `/api/alert-rules/{rid}` | put_rule |
| GET | `/api/reports` | reports |
| GET | `/api/reports/{rid}` | report |
| POST | `/api/reports/generate` | gen_report |
| GET | `/api/export/records.csv` | export_csv |
| GET | `/api/sources` | sources |
| POST | `/api/sources/{sid}/run` | run_source |
| POST | `/api/sources/csv/upload` | upload |
| GET | `/api/admin/users` | users |
| POST | `/api/admin/users` | new_user |
| GET | `/api/admin/audit` | audit |
| GET | `/api/admin/retention` | retention |
| PUT | `/api/admin/retention` | put_retention |
| GET | `/api/eval` | evaluation |
| POST | `/api/pipeline/run` | pipeline |
| GET | `/api/search` | search |
