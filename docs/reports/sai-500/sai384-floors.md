# SAI-384 seed floors on Qwen/Qwen3-Embedding-0.6B (1024)

Median over candidate-r1..r3. Pass needs recall >= 0.50, relevance >= 0.50, mean_regions >= 2.0, multi_region >= 4, unrelated_with_notes <= 1, violations 0.

## no prompt (today)

| graph | related top cosine (min..max) | unrelated top cosine (1st, 2nd) |
|---|---|---|
| candidate-r1 | 0.589..0.717 | 0.531, 0.479 |
| candidate-r2 | 0.592..0.718 | 0.516, 0.480 |
| candidate-r3 | 0.592..0.746 | 0.510, 0.479 |

| floor | recall | relevance | mean_regions | multi_region | unrelated_with_notes | violations | pass |
|---|---|---|---|---|---|---|---|
| 0.3 | 0.491 | 0.350 | 3.000 | 5 | 17 | 0 | no |
| 0.35 | 0.491 | 0.350 | 3.000 | 5 | 15 | 0 | no |
| 0.4 | 0.491 | 0.350 | 3.000 | 5 | 9 | 0 | no |
| 0.45 | 0.491 | 0.350 | 3.000 | 5 | 3 | 0 | no |
| 0.5 | 0.354 | 0.366 | 2.400 | 4 | 1 | 0 | no |
| 0.55 | 0.354 | 0.466 | 2.400 | 4 | 0 | 0 | no |
| 0.6 | 0.224 | 0.573 | 1.600 | 2 | 0 | 0 | no |
| 0.65 | 0.033 | 0.333 | 0.400 | 1 | 0 | 0 | no |
| 0.7 | 0.033 | 1.000 | 0.200 | 0 | 0 | 0 | no |
| 0.75 | 0 | 0 | 0 | 0 | 0 | 0 | no |
| 0.8 | 0 | 0 | 0 | 0 | 0 | 0 | no |

## query prompt

| graph | related top cosine (min..max) | unrelated top cosine (1st, 2nd) |
|---|---|---|
| candidate-r1 | 0.554..0.730 | 0.457, 0.437 |
| candidate-r2 | 0.554..0.730 | 0.457, 0.432 |
| candidate-r3 | 0.562..0.746 | 0.457, 0.434 |

| floor | recall | relevance | mean_regions | multi_region | unrelated_with_notes | violations | pass |
|---|---|---|---|---|---|---|---|
| 0.3 | 0.594 | 0.432 | 3.400 | 5 | 9 | 0 | no |
| 0.35 | 0.594 | 0.432 | 3.400 | 5 | 6 | 0 | no |
| 0.4 | 0.594 | 0.432 | 3.400 | 5 | 2 | 0 | no |
| 0.45 | 0.594 | 0.432 | 3.400 | 5 | 1 | 0 | no |
| 0.5 | 0.554 | 0.585 | 2.800 | 4 | 0 | 0 | yes |
| 0.55 | 0.497 | 0.580 | 2.800 | 4 | 0 | 0 | no |
| 0.6 | 0.267 | 0.654 | 1.400 | 2 | 0 | 0 | no |
| 0.65 | 0.133 | 0.750 | 0.800 | 1 | 0 | 0 | no |
| 0.7 | 0.033 | 1.000 | 0.200 | 0 | 0 | 0 | no |
| 0.75 | 0 | 0 | 0 | 0 | 0 | 0 | no |
| 0.8 | 0 | 0 | 0 | 0 | 0 | 0 | no |
