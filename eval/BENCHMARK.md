# Model benchmark (PRD 8.3)

Run 07 Nov 2026. The same three questions (category, sentiment, intent) on 240 labelled synthetic posts and 102 real Rajkot records labelled blind by an AI annotator. The production pipeline adds a relevance screen and more facets, so these are candidate comparisons, not pipeline scores.

Accuracy and macro-F1. Throughput is records per minute at concurrency 6 on one DGX Spark, with latency per record.

| Candidate | Set | Category F1 / acc | Sentiment F1 / acc | Intent F1 / acc | Gujarati cat acc | Hindi cat acc | English cat acc | Records/min | Latency s |
|---|---|---|---|---|---|---|---|---|---|
| Keyword baseline | labelled set | 0.4567 / 0.4667 | 0.2725 / 0.3063 | 0.0785 / 0.1867 | 0.4198 | 0.4262 | 0.5294 | n/a | n/a |
| Keyword baseline | real records | 0.3797 / 0.6961 | 0.5358 / 0.7143 | 0.3077 / 0.8571 | 0.6667 | 0.6 | 0.716 | n/a | n/a |
| pplx-decider flash (4.5B) | labelled set | 0.8783 / 0.875 | 0.7991 / 0.8694 | 0.9217 / 0.9289 | 0.8765 | 0.8525 | 0.9265 | 309 | 1.16 |
| pplx-decider flash (4.5B) | real records | 0.5668 / 0.8922 | 0.7128 / 0.7381 | 1.0 / 1.0 | 0.8 | 0.8 | 0.9136 | 309 | 1.16 |
| pplx-decider full (27B) | labelled set | 0.9347 / 0.9333 | 0.8801 / 0.9505 | 0.9333 / 0.9467 | 0.963 | 0.9508 | 0.9118 | 65 | 5.54 |
| pplx-decider full (27B) | real records | 0.6991 / 0.9118 | 0.8417 / 0.881 | 1.0 / 1.0 | 0.8667 | 0.8 | 0.9259 | 65 | 5.54 |
| Gemma 4 12B, JSON schema | labelled set | 0.9043 / 0.9042 | 0.6624 / 0.8919 | 0.5649 / 0.8089 | 0.8889 | 0.9508 | 0.9265 | 188 | 1.9 |
| Gemma 4 12B, JSON schema | real records | 0.9338 / 0.9216 | 0.5549 / 0.8333 | 0.083 / 0.2619 | 0.8 | 1.0 | 0.9383 | 188 | 1.9 |

## Selection

| Consideration | Decider | Gemma 4 12B | Keywords |
|---|---|---|---|
| Confidence per prediction | Probability for every option | None | None |
| Output guaranteed in the label set | Yes | Yes, by schema | Yes |
| Deployment | Same on-premises model host as ARGUS | Same machine | None |
| Licensing | Check the model card before an RMC deployment | Gemma terms | None |

The full tier labels; the flash tier screens, because it is an order of magnitude cheaper and a non-civic post needs nothing more. The generator is kept for what a discriminator cannot do: gist, key phrases, location mentions and summaries.
