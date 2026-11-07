# Model evaluation, 2026-11-07T12:46 UTC

**Deployment status:** Restricted to a human-reviewed pilot (PRD 14.1): no reviewer-labelled, representative Rajkot set exists yet. Create one in the Annotation page.

Synthetic labelled set authored with the demo posts. Real-data figures use records labelled blind by an AI annotator, not by qualified reviewers.

Models: `{"embed": "pplx-embed-v1-0.6b", "prompt": "2026-11-07.5", "decider": "pplx-decider-v1.2", "generator": "osint-argus-gemma4"}`

Scoring: sentiment scored on civic records with a definite gold label (gold 'uncertain' excluded); strict figure keeps all five labels.

## Real Rajkot records (AI-annotated, blind)

Labels were written by an AI annotator without seeing model output. The test half (102 records) was never used to refine the questions; the dev half (98 records) was. They come from the sources running today, so they are mostly news headlines: 42 of the 102 test records are civic.

Test half: relevance precision 0.9286, recall 0.9286, F1 0.9393.

| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| test overall | 102 | 0.701 / 0.9118 | 0.8162 / 0.8333 (42) | 0.4878 / 0.9524 | 1.0 | 0.9393 | None (0) |
| test en | 81 | 0.72 / 0.9383 | 0.8737 / 0.931 (29) | 1.0 / 1.0 | 1.0 | 0.96 | None (0) |
| test gu | 15 | 0.4769 / 0.7333 | 0.65 / 0.6 (10) | 0.4444 / 0.8 | 1.0 | 0.7847 | None (0) |
| test hi | 5 | 1.0 / 1.0 | 0.4 / 0.6667 (3) | 1.0 / 1.0 | 1.0 | 1.0 | None (0) |
| test mixed | 1 | 1.0 / 1.0 | 0.0 / None (0) | 0.0 / None | 1.0 | 1.0 | None (0) |
| dev overall | 98 | 0.9817 / 0.9694 | 0.7024 / 0.8 (35) | 0.6617 / 0.9714 | 0.9388 | 0.9669 | None (0) |

Issue type accuracy 0.8889 (36 records whose category also matched); kind-of-text accuracy 0.9744. Gates on the test half: category macro-F1 FAIL (0.701), sentiment macro-F1 PASS (0.8162). Macro-F1 here runs over the labels present, several with very few examples, so accuracy is the steadier number.

## Labelled synthetic set

240 posts authored with their labels: every language, category, intent and sentiment.

| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 240 | 0.9218 / 0.9208 | 0.8907 / 0.9459 (222) | 0.9343 / 0.9467 | 0.8917 | 1.0 | 0.9947 (189) |
| en | 68 | 0.9147 / 0.9118 | 0.9029 / 0.8852 (61) | 0.9387 / 0.9365 | 1.0 | 1.0 | 1.0 (54) |
| gu | 81 | 0.9635 / 0.963 | 0.9774 / 0.9868 (76) | 0.7651 / 0.9474 | 0.9136 | 1.0 | 1.0 (60) |
| hi | 61 | 0.9337 / 0.9344 | 0.9333 / 0.9649 (57) | 0.9664 / 0.9655 | 0.9344 | 1.0 | 0.98 (50) |
| mixed | 30 | 0.7553 / 0.8 | 0.4815 / 0.9286 (28) | 0.5427 / 0.9286 | 0.5 | 1.0 | 1.0 (25) |
| romanized gu/hi | 62 | 0.8703 / 0.871 | 0.4934 / 0.9492 (59) | 0.6239 / 0.9492 | 0.5806 | 1.0 | 1.0 (56) |

Language: 9 of 240 posts were left 'unknown' because the model's confidence was under 0.40, which is the intended behaviour for romanised text it cannot place. Accuracy on the rest: 0.9264.

Gate category macro-F1 >= 0.80: **PASS** (0.9218); sentiment macro-F1 >= 0.75: **PASS** (0.8907; strict five-label figure 0.7075).

### By content type (PRD 8.3)

| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| first person | 3 | 1.0 / 1.0 | 1.0 / 1.0 (3) | 1.0 / 1.0 | 1.0 | 1.0 | 1.0 (2) |
| multi issue | 18 | 0.4841 / 0.5556 | 0.4857 / 0.9444 (18) | 1.0 / 1.0 | 0.8333 | 1.0 | 1.0 (17) |
| near duplicate | 18 | 1.0 / 1.0 | 0.4706 / 0.8889 (18) | 0.5778 / 0.8889 | 1.0 | 1.0 | 1.0 (18) |
| negation | 9 | 1.0 / 1.0 | 1.0 / 1.0 (9) | 1.0 / 1.0 | 1.0 | 1.0 | 1.0 (8) |
| news report | 16 | 1.0 / 1.0 | 0.2857 / 0.75 (16) | 1.0 / 1.0 | 1.0 | 1.0 | 1.0 (8) |
| question | 20 | 0.8933 / 0.9 | 0.6522 / 0.9333 (15) | 0.4857 / 0.9444 | 1.0 | 1.0 | 1.0 (13) |
| sarcasm | 19 | 0.8444 / 0.8947 | 1.0 / 1.0 (19) | 0.2941 / 0.7895 | 0.7895 | 1.0 | 0.9333 (15) |

Multi-issue posts: a second gold service was found in 13 of 18 (recall 0.7222). Translated pairs: 18 of 18 posts share a cluster with their partner; 3 other posts were merged wrongly. Location precision 0.9799 over 199 sub-city assignments. Complaint-versus-other macro-F1 0.943. Issue type and kind of text have no gold labels in this set.

## Category confusion (gold -> predicted)

- roads_infrastructure: roads_infrastructure 27
- drainage_sewerage: drainage_sewerage 22, roads_infrastructure 2, public_health_sanitation 1
- waste_management: waste_management 26, public_health_sanitation 1
- water_supply: water_supply 27
- traffic_parking: traffic_parking 23, roads_infrastructure 2
- street_lighting: street_lighting 23
- public_health_sanitation: public_health_sanitation 20, drainage_sewerage 3
- parks_public_spaces: parks_public_spaces 18, waste_management 2, public_health_sanitation 1, street_lighting 1, traffic_parking 1
- other_civic: other_civic 20, public_health_sanitation 3, parks_public_spaces 1, traffic_parking 1
- not_civic: not_civic 15

## Sentiment confusion (civic records)

- negative: negative 145, neutral 3
- positive: positive 28, neutral 2
- neutral: neutral 33, positive 3, negative 2
- uncertain: neutral 2, negative 1
- mixed: mixed 4, negative 2

## Intent confusion (civic records)

- complaint: complaint 135, general 5, appreciation 3, question 2
- appreciation: appreciation 28
- general: general 18
- suggestion: suggestion 15, complaint 1
- question: question 17, complaint 1

## Language confusion (gold, -rom = romanised)

- gu: gu 62
- hi: hi 48
- en: en 68
- mixed-rom: mixed 15, gu 8, hi 5, unknown 2
- hi-rom: hi 9, unknown 3, mixed 1
- gu-rom: gu 12, unknown 4, hi 2, mixed 1

## Reviewer agreement (live workflow)

No reviews recorded yet; agreement is reported once analysts verify records in the dashboard.
