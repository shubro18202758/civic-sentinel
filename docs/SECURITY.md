# Security controls and test evidence (PRD 12.2, 14.1)

Written for the reviewer who signs off a production release. An independent test is still required by the PRD and has not happened; this records what the build team did and tested.

## Controls

| Area | What is in place | Tested by |
|---|---|---|
| Authentication | PBKDF2-SHA256 (200,000 rounds, per-user salt); signed JWT sessions, 12 h; signature, expiry and algorithm verified; `none` and foreign-key tokens refused | `tests/test_authz.py` |
| Password rules | At least 10 characters, not common, must not contain the username; new accounts and resets must choose a new password at first sign-in; changing a password ends old sessions | `tests/test_authz.py`, `scripts/ui_check.py` |
| Brute force | Account locks for 5 minutes after 5 failures; an address is throttled after 30 failures in 10 minutes, using the real client address behind a proxy trusted by `CIVIC_TRUSTED_PROXIES`; unknown usernames cost the same as wrong passwords, so timing does not reveal accounts; all audited | `tests/test_authz.py` |
| Authorisation | One permission per route, in `civic/auth.py`; the role is read from the database on each request, not trusted from the token; department users filtered in every analytic query through one scoped view | `tests/test_authz.py` walks every route for anonymous and every role |
| Input handling | Parameterised SQL; validated review labels, rule parameters, taxonomy, upload types and sizes; `must_match` patterns compile-checked | `tests/test_reports_lifecycle.py`, `tests/test_review.py` |
| Stored XSS | All dynamic text escaped before reaching the page; only `http(s)` source links stored and rendered; strict Content-Security-Policy with no inline script. Downloaded HTML reports carry their own policy, escape raw HTML, have image syntax switched off and keep only web links; excerpts inside reports cannot carry Markdown | `scripts/ui_check.py` plants payloads and checks they do not run; `tests/test_hardening.py` |
| Spreadsheet injection | Cells starting with `= + - @` are neutralised in every CSV export | `tests/test_reports_lifecycle.py` |
| Server-side request forgery | Feeds added by an administrator must resolve to public addresses, checked when added, at each fetch and on every redirect. Webhook addresses are checked when saved and when sent. PDF rendering refuses every external fetch. File-reading connectors are not available through the API | `tests/test_ingest.py`, `tests/test_hardening.py` |
| Prompt injection | Public text is delimited as data in every prompt; text addressed to an AI system is detected, not summarised and sent to a person; labels come from a discriminator that cannot follow instructions; numbers in generated prose are verified | `tests/test_review.py`, `scripts/smoke_live.py` on the real models |
| Headers | CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, HSTS behind TLS, `Cache-Control: no-store` on the API | `tests/test_reports_lifecycle.py` |
| Upload limits | 50 MB by default, checked by header and by counting bytes as they arrive, so a chunked request cannot exceed it | `tests/test_ingest.py`, `tests/test_hardening.py` |
| Failure handling | An unexpected error returns a generic JSON 500 with a request id and the normal security headers; the detail goes to the service log only. Anonymous requests do not write to the audit log | `tests/test_hardening.py` |
| Audit | Sign-ins, record views, reviews, exports with row counts, all mutations with actor and status, permission and rule changes with old and new values; hash chain with verification | `tests/test_authz.py`, `tests/test_reports_lifecycle.py` |
| Secrets | Environment or git-ignored `.env`; JWT secret file mode 600; source credentials never stored in the database; API keys in feed addresses are redacted from feed state, run history and errors; a webhook's path is never logged or stored with its delivery record; production start refuses defaults; outside demo mode, any account still using a published demo password is disabled at start | `tests/test_authz.py`, `tests/test_hardening.py` |
| Transport | Everything binds to loopback by default; TLS at the reverse proxy for anything else (`docker-compose.yml`, `deploy/Caddyfile`) | Production start refuses a non-loopback bind without it |
| Third-party code | Chart.js 4.4.1 and Leaflet 1.9.4 served locally from `web/vendor`; pinned Python dependencies; `pip-audit` on 7 Nov 2026 found no known vulnerabilities | `pip-audit -r requirements.txt` |
| Static analysis | Ruff with the Bandit-derived security rules across `civic/`, with documented exceptions in `pyproject.toml` | `ruff check` |

## Threat notes

- **Malicious public post.** The main untrusted input. It cannot run in the browser, cannot execute in Excel, cannot steer labels, and has limited ability to steer a gist, which is why analysts see the original beside it and summaries cite records.
- **Stolen session.** Tokens live in the browser's localStorage, so the strict CSP and escaping are the defence against theft. A password change or disabling the user ends the session at once.
- **Compromised administrator.** Can read and erase data, but every action is audited and the chain shows tampering. A database superuser could rewrite the whole chain from the start: ship the audit log or its latest hash off the machine if that threat matters.
- **Shared infrastructure.** The pilot's database is a container shared with other projects on one machine, with a development password. Production needs its own instance (`DEPLOYMENT.md`).

## Known gaps

| Gap | Why it matters | Who closes it |
|---|---|---|
| No independent penetration test | The PRD requires security testing before production | RMC commissions it |
| No encryption at rest in the pilot | Public text and analyst notes in the clear on disk | Deployment: encrypted volume |
| Session tokens cannot be revoked one by one | Only by changing the password or disabling the user | Acceptable for the pilot; review for production |
| No single sign-on or second factor | Passwords only | Add if RMC's identity provider requires it |
| Unusual login detection | Failures are throttled and audited, but nobody is alerted | Ship logs to RMC's monitoring |
| Off-site backup | Backups sit on the same disk until copied | Deployment |

PRD 14.1 says no production release until access control, retention behaviour and audit logging have passed security testing. The automated tests above cover those behaviours; they are evidence for that test, not a substitute for it.
