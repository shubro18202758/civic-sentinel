# Privacy, security and responsible-AI controls (PRD 12)

| Requirement | Control |
|---|---|
| Collect only what the purpose needs | Text, timestamp, source URL/id, language. No usernames, handles (redacted to `@[user]` before storage), profile data, images or follower graphs. `author_ref` column exists but is never populated. |
| Authorised access methods | Keyless public endpoints with a descriptive User-Agent; sources that refuse are left refused (no UA spoofing, no scraping of blocked pages). |
| Retention and deletion | `retention_days` per deployment; purge job every 6 h; soft-delete keeps an audit stub only. |
| Least privilege | Five roles enforced on every route by the backend (`civic/auth.py`); department users see only their categories; exports need analyst+. |
| Audit | Every POST/PUT, login, record view, export, review, alert change, rule change and retention change is logged with actor and time. |
| Misclassification | Every label carries its probability; reviewers correct; corrections override and are measured (reviewer correction rate = evaluation input). |
| Location errors | explicit / inferred / unknown method on every record; approximate centroids only; coverage shown on the map. |
| Spam / coordination | near-duplicate clusters count once; alerts use independent clusters, baselines and minimum samples. |
| Misleading summaries | citations verified against the evidence set; unverifiable citations removed; small samples refused. |
| Overstated opinion | "not a representative poll" on every page and report. |
| No automated consequences | the platform exposes signals and evidence; no auto-filing, no public replies, no action against individuals. |

Open for RMC: DPDP Act 2023 legal review, retention period sign-off, deployment boundary (all services here are loopback-only), credential procurement for platforms that require it.
