# Non-functional measurements (PRD section 11)

Measured 07 Nov 2026 18:39 IST on the pilot machine (DGX Spark, with the model services running). Reproduce with `scripts/loadtest.py`. Targets are the PRD's proposed pilot targets, measured against this documented workload.

## Dashboard response time

Dataset: 100,000 records over 180 days in a separate database, about 40% relevant, near-duplicates, locations and a review queue. Workload: 8 concurrent analysts with no think time for 120 s, 3,536 requests (29.5 per second).

**Target p95 under 3 s: met for every view.** Overall p95 719 ms. Server errors: 0.

| View | Requests | p50 ms | p95 ms | Max ms |
|---|---|---|---|---|
| Overview 7 days | 267 | 185 | 419 | 554 |
| Overview 30 days | 310 | 250 | 429 | 713 |
| Overview 180 days | 281 | 279 | 447 | 577 |
| Records, newest | 245 | 131 | 313 | 474 |
| Records, text search | 295 | 108 | 282 | 505 |
| Records, category and sentiment | 269 | 147 | 325 | 433 |
| Records, least confident | 254 | 131 | 299 | 476 |
| Records, area | 263 | 62 | 233 | 398 |
| Geographic 30 days | 275 | 286 | 451 | 649 |
| Departments 7 days | 263 | 271 | 461 | 659 |
| Trends 28 days | 290 | 532 | 765 | 1083 |
| Alerts | 264 | 31 | 185 | 306 |
| Record detail | 260 | 767 | 1800 | 2503 |

## Ingestion

Insert with deduplication, per record, one connection: 14,136 records per minute (2000 in 8.5 s). The limit on the pipeline is analysis, not storage.

## Measured on the live pilot

- Ingestion to dashboard: p50 106.3 min, p95 289.2 min over 37 records (target p95 under 15 min). Publication to dashboard, where the source's timestamp is usable: p50 279.7 min, p95 1270.0 min.
- Processing reliability: 1317 analysed, 0 failed on the record itself, 0 held back by an outage; success rate 1.0 (target 0.99).
- Availability so far: 1.0 from 32 heartbeats since 2026-11-07T10:42:32.809705+00:00. A month of pilot operation is needed before this number means much.

