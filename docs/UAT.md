# User acceptance test script

For RMC's stakeholders, run on the pilot with a facilitator. It walks PRD section 20's definition of done from each user's chair. Allow about 30 minutes per group. Mark each step Pass, Fail or Comment, and copy findings into `PILOT_REPORT.md`.

Accounts: create real ones in Administration, or use the pilot's demo accounts (`muni`, `analyst`, `dept_roads`, `viewer`, `admin`), then change them.

## Municipal administrator

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Open Overview. Change the window to 30 days, then a custom range | Every number shows its window and denominator; the page says online feedback is not a poll | |
| 2 | Read the department table | Each department shows its count, the previous period and the change | |
| 3 | Open Emerging issues and open alerts, then one alert | The alert states its condition, window, area, sources and numbers | |
| 4 | Reports: generate a monthly report; download the PDF | Executive summary, department breakdown, trends, emerging concerns, geography, evidence, recommendations, coverage and limits; Gujarati text renders | |
| 5 | Is this useful for your weekly review? What is missing? | Comment | |

## Department head

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Sign in with a department account | Only your department's data appears on every page | |
| 2 | Try to open a record from another department by its link or id | Refused | |
| 3 | Read your card in Department Analytics | Volume, change, recurring issue types, areas, uncertain findings, priorities | |
| 4 | Open citations in the summary | Each opens the record it came from, with a link to the source | |
| 5 | Would you investigate the suggested priorities? Are they actionable? | Comment | |

## Analyst or reviewer

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Issue Explorer: filter by date, source, language, category, sentiment, intent, area, review status | The table updates; the same filters apply to Export CSV | |
| 2 | Open the review queue | Least confident first, each with the reason it needs a person | |
| 3 | Correct a category and sentiment, with a note | The record shows the correction and the model's original; the history shows you, the time and the note; counts change | |
| 4 | Reject a wrong location; add a right one | The rejected place leaves the map; the record shows reviewer-verified | |
| 5 | Flag a record misleading | It stays visible and leaves the counts | |
| 6 | Find a near-duplicate; mark the whole cluster | All copies change; they counted once before and after | |
| 7 | Search in Gujarati, in meaning rather than exact words | Relevant records in any language | |
| 8 | Alerts: acknowledge one, dismiss another with a note | The note and your name are kept; a dismissed condition stays quiet for a week unless it gets worse | |
| 9 | Annotation: label ten records | The model's answer is hidden; progress and results appear | |
| 10 | Is the Gujarati and romanised labelling trustworthy? Where is it wrong? | Comment, with record ids | |

## Public relations and read-only stakeholders

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Sign in as a viewer | Dashboards and reports; no Issue Explorer | |
| 2 | Open a report | Sentiment and intent tables; source excerpts withheld | |
| 3 | Does the framing avoid claiming to speak for all residents? | Comment | |

## RMC IT

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Administration > Data sources: add a test RSS feed; run it | Records arrive; running it again adds no duplicates | |
| 2 | Add a feed with a wrong URL; run it | The failure shows in its health and details; other sources carry on; an alert appears if it persists | |
| 3 | Upload a sample CSV with a location column | Records arrive; location evidence reads metadata | |
| 4 | Create a user; sign in as them | They must choose a new password; then see only their role's pages | |
| 5 | Change a rule threshold; change retention; look in the audit log | Both appear with who, when, old and new values; Verify chain reports intact | |
| 6 | Erase a test record by URL; run its source again | The record is gone and does not return; the register shows the request | |
| 7 | Run a backup and a restore drill | Row counts match | |
| 8 | Sign in from a keyboard only, and on a phone | The main workflows work; no sideways scrolling | |
| 9 | Review `SECURITY.md`, `PRIVACY.md`, `DEPLOYMENT.md` | Comment | |

## Sign-off

| Group | Name | Date | Accepted / accepted with conditions / rejected | Conditions |
|---|---|---|---|---|
| Municipal administration | | | | |
| Department heads | | | | |
| Analysts | | | | |
| Public relations | | | | |
| RMC IT | | | | |
| Product owner: pilot handover approved | | | | |
