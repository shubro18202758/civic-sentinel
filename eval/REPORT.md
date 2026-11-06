# Model evaluation - 2026-11-06T17:18 UTC

Synthetic labelled set authored with the demo posts; a Rajkot-sourced, reviewer-labelled set must replace it before any production claim.

Records evaluated: 240. Models: `{"embed": "pplx-embed-v1-0.6b", "decider": "pplx-decider-v1.2", "generator": "osint-argus-gemma4"}`

| Slice | n | Category macro-F1 | Sentiment macro-F1 | Intent macro-F1 | Language acc | Relevance F1 | Location recall |
|---|---|---|---|---|---|---|---|
| overall | 240 | 0.8924 | 0.6913 | 0.7722 | 0.8833 | 0.9099 | 0.9947 (189) |
| en | 68 | 0.8967 | 0.7347 | 0.927 | 1.0 | 0.9505 | 1.0 (54) |
| gu | 81 | 0.9462 | 0.5564 | 0.6345 | 0.9259 | 0.8745 | 1.0 (60) |
| hi | 61 | 0.9011 | 0.6778 | 0.9664 | 0.9836 | 1.0 | 0.98 (50) |
| mixed | 30 | 0.6863 | 0.3145 | 0.5427 | 0.3 | 0.8148 | 1.0 (25) |
| romanized gu/hi | 62 | 0.8061 | 0.3243 | 0.4972 | 0.5484 | 0.8203 | 1.0 (56) |

Gate category macro-F1 >= 0.80: **PASS**; sentiment macro-F1 >= 0.75: **FAIL**.

## Category confusion (gold -> predicted)

- not_civic: not_civic 15
- other_civic: other_civic 16, public_health_sanitation 3, roads_infrastructure 2, not_civic 2, parks_public_spaces 1, traffic_parking 1
- parks_public_spaces: parks_public_spaces 18, waste_management 2, traffic_parking 1, street_lighting 1, public_health_sanitation 1
- public_health_sanitation: public_health_sanitation 19, drainage_sewerage 3, waste_management 1
- water_supply: water_supply 27
- street_lighting: street_lighting 23
- drainage_sewerage: drainage_sewerage 22, roads_infrastructure 2, public_health_sanitation 1
- waste_management: waste_management 26, public_health_sanitation 1
- traffic_parking: traffic_parking 22, roads_infrastructure 2, not_civic 1
- roads_infrastructure: roads_infrastructure 27