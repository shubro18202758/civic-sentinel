# Model evaluation - 2026-11-06T20:13 UTC

Synthetic labelled set authored with the demo posts; a Rajkot-sourced, reviewer-labelled set must replace it before any production claim.

Records evaluated: 240. Models: `{"embed": "pplx-embed-v1-0.6b", "prompt": "2026-11-07.3", "decider": "pplx-decider-v1.2", "generator": "osint-argus-gemma4"}`

Scoring: sentiment scored on civic records with a definite gold label (gold 'uncertain' excluded); strict figure keeps all five labels.

| Slice | n | Category F1 / acc | Sentiment F1 / acc (n) | Intent F1 / acc | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 240 | 0.8878 / 0.8917 | 0.905 / 0.9414 (222) | 0.7698 / 0.9333 | 0.9083 | 0.9099 | 0.9947 (189) |
| en | 68 | 0.8967 / 0.8971 | 0.9398 / 0.918 (61) | 0.9172 / 0.9206 | 1.0 | 0.9505 | 1.0 (54) |
| gu | 81 | 0.9462 / 0.9506 | 0.9524 / 0.9605 (76) | 0.6345 / 0.9342 | 0.9383 | 0.8745 | 1.0 (60) |
| hi | 61 | 0.9011 / 0.9016 | 0.9333 / 0.9649 (57) | 0.9664 / 0.9655 | 0.9672 | 1.0 | 0.98 (50) |
| mixed | 30 | 0.6463 / 0.7 | 0.4717 / 0.8929 (28) | 0.402 / 0.8929 | 0.5 | 0.8148 | 1.0 (25) |
| romanized gu/hi | 62 | 0.7877 / 0.8065 | 0.4887 / 0.9153 (59) | 0.4952 / 0.9153 | 0.6452 | 0.8203 | 1.0 (56) |

Gate category macro-F1 >= 0.80: **PASS** (0.8878); sentiment macro-F1 >= 0.75: **PASS** (0.905; strict five-label figure 0.7205).

## Category confusion (gold -> predicted)

- roads_infrastructure: roads_infrastructure 27
- drainage_sewerage: drainage_sewerage 22, roads_infrastructure 2, public_health_sanitation 1
- waste_management: waste_management 26, public_health_sanitation 1
- water_supply: water_supply 26, not_civic 1
- traffic_parking: traffic_parking 22, roads_infrastructure 2, not_civic 1
- street_lighting: street_lighting 23
- public_health_sanitation: public_health_sanitation 19, drainage_sewerage 3, waste_management 1
- parks_public_spaces: parks_public_spaces 18, waste_management 2, public_health_sanitation 1, street_lighting 1, traffic_parking 1
- other_civic: other_civic 16, public_health_sanitation 3, roads_infrastructure 2, not_civic 2, parks_public_spaces 1, traffic_parking 1
- not_civic: not_civic 15

## Sentiment confusion (civic records)

- negative: negative 141, neutral 5, uncertain 2
- mixed: mixed 4, negative 2
- neutral: neutral 36, negative 1, uncertain 1
- positive: positive 28, neutral 2
- uncertain: negative 2, neutral 1

## Intent confusion (civic records)

- complaint: complaint 134, general 5, other 2, question 2, appreciation 2
- suggestion: suggestion 15, complaint 1
- question: question 15, complaint 2, other 1
- general: general 18
- appreciation: appreciation 28

## Language confusion (gold, -rom = romanised)

- mixed-rom: mixed 15, gu 9, hi 6
- en: en 68
- gu-rom: gu 14, hi 4, mixed 1
- hi-rom: hi 11, mixed 1, gu 1
- hi: hi 48
- gu: gu 62

## Reviewer agreement (live workflow)

No reviews recorded yet; agreement is reported once analysts verify records in the dashboard.
