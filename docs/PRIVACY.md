# Privacy, data handling and responsible-AI controls (PRD 9.2, 12)

Written for RMC's data-protection and legal reviewers. It describes what the software does. It is not legal advice, and the decisions marked **RMC decides** are not the software's to make.

## What is collected

| Data | Kept | Why |
|---|---|---|
| Post text | Yes, original wording with `@handles` replaced by `@[user]` before storage | The evidence every finding links back to |
| Source id, record id, source link, publication and ingestion times | Yes. Mastodon and Bluesky post ids contain the account name, so those ids are stored as a one-way hash. A source link is the evidence and is kept as published, which means a social link can still show an account name; only users with record access see links | Provenance and deduplication |
| Usernames, display names, profile data, follower graphs, images | No | Not needed. Reddit bylines are stripped from feeds; connectors do not request author fields for storage. `records.author_ref` exists and is never populated |
| Personal details a person wrote in their own post, such as a phone number or a name | Yes, as part of the text | Not automatically detected. Use deletion if one is reported (below) |
| Account names, sign-ins, actions of dashboard users | Yes, in the audit log | Accountability |

No facial recognition, no profiling of individuals, no inference of political affiliation, no per-person view of any kind. There is no search by author, because authors are not stored.

## Access

Five roles, enforced by the server on every route (`tests/test_authz.py` walks the route table and fails if a route has no permission):

| Role | Sees | Can do |
|---|---|---|
| Viewer | Dashboards and reports, without source text | Read |
| Department user | Their department's records, alerts, topics and report section only | Read, export their own scope |
| Analyst | All records | Review, annotate, triage alerts, generate reports, export |
| Municipal administrator | Cross-department analytics and all records, the audit log, indicators | Configure alerts, triage, generate reports, export |
| System administrator | Everything | Users, sources, retention, deletion, taxonomy, backups |

Viewing a record, exporting, reviewing and every configuration change are audited. The audit log is hash-chained, so an edit or removal is detectable (Administration > Audit log > Verify chain).

## Retention and deletion

- **Retention.** Every record has an expiry: a default period (180 days, set in Administration) or one set per source. A job every 6 hours removes expired records' text, link and metadata and everything derived from them. What remains is an empty stub whose id is a one-way hash, plus a hash that stops a still-listed feed item being re-collected. **RMC decides the period.**
- **Erasure for a data-subject request or takedown.** Administration > Retention and deletion, by record id, source URL or whole source, with a required reason. The record, its analysis, reviews and labels are deleted. Alert evidence lists lose it. Summaries and emerging topics that used it are removed and rebuilt at the next refresh without it, and an emerging alert's title is withheld because it was written from those posts. In stored reports, lines citing it are replaced and the department sections are dropped. Only one-way hashes remain, and an erasure by URL records a hash of the URL in the register rather than the URL, which stop it being re-ingested. Each request goes in a register with who, when, why and how many records. Backups age out with rotation (14 days by default), so erased data can persist in a backup until then.
- **Proposed process for requests** (**RMC decides** the owner and timelines): the request reaches RMC's designated officer; the officer finds the record by searching its text or URL; an administrator erases it with the request reference as the reason; the register entry is the record of completion.

## Automated decisions and safeguards (PRD 12.3)

| Risk | Safeguard in the product |
|---|---|
| Wrong sentiment or category | A calibrated probability on every prediction; low-confidence records go to a verification queue with the reason shown; reviewers correct; per-language evaluation |
| Wrong location | Evidence method on every location (explicit, metadata, inferred, reviewer-verified); reviewers confirm or reject; "Rajkot" alone is not counted as located; points are approximate centroids, never post coordinates |
| Coordinated or spam activity | Copies and reports of one incident count once in every metric; a `suspicious_volume` alert shows bursts of near-identical posts on social and forum sources for verification, while news syndication does not count |
| False alerts | Baselines that ignore windows when sources were silent, scaling for overall source activity, minimum samples, flags for a single source, a new source or a short history; analysts dismiss and the same condition stays quiet unless it gets worse |
| Language bias | Results reported per language and content type (`eval/REPORT.md`) |
| Misleading summaries | Summaries are claims each tied to records; a claim with no valid citation is dropped; numbers in report prose must appear in the statistics or a rule-based text is used; thin evidence yields "insufficient evidence"; text addressed to an AI system in a post is not summarised and is sent to a person |
| Misuse of personal data | Minimisation, roles, audit, no per-person views |
| Overstated opinion | The disclaimer on every page and report; every number shows its window and denominator |
| Synthetic data mistaken for real | Off in all live figures by default; a banner and a mark on every record whenever it is shown; alerts, topics and reports computed while it is included are marked |

The platform never files a complaint, replies in public, or acts on a person. It produces signals for people to verify.

## Data flows

Everything runs inside the deployment boundary. `DEPLOYMENT.md` lists exactly what leaves it: requests to the configured sources, map-tile requests unless disabled, and alert notifications if configured, which carry no source text.

## Lawful basis and terms: open items

- **DPDP Act 2023 (RMC decides, with counsel).** The Rules were notified on 13 November 2025 with a phased rollout; published summaries give 13 May 2027 as the full compliance date. Counsel should confirm how the Act applies, including the treatment of personal data that a person has made publicly available, and RMC's position as a data fiduciary. These dates come from published legal summaries, not the gazette, so treat this as a question for review, not a finding.
- **Source terms (RMC decides).** Keyless feeds are fetched as their publishers offer them, with a descriptive User-Agent and rate limits honoured, and refusals are never worked around. Whether a government body's use of a given platform's public feed fits that platform's terms must be checked per source: `SOURCE_FEASIBILITY.md` is the starting point.
- **Reddit, in particular,** publishes Data API terms that distinguish commercial use; RMC should confirm its use, or switch that connector off, before production.
- **Sign-offs still open:** retention period, deployment boundary, officer for data-subject requests, independent security test (`SECURITY.md`).
