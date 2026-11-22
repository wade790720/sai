# SAI-392/403 link-pass numbers on Qwen/Qwen3-Embedding-0.6B + Qwen/Qwen3-Reranker-0.6B

## 1. Embedding pool per new concept (candidate-r1..r3)

| k | reachable / both grown (r1, r2, r3) | total |
|---|---|---|
| 3 | 5/7, 4/9, 5/9 | 14/25 |
| 5 | 6/7, 5/9, 6/9 | 17/25 |
| 10 | 6/7, 8/9, 6/9 | 20/25 |

## 2. Rerank scores on the pairs qwen3-rerank scored

- qwen3-rerank (stored): n 1406, quartiles 0.226 / 0.262 / 0.315, p90 0.383, >= 0.5: 40 (2.8%)
- Qwen/Qwen3-Reranker-0.6B (now): n 1406, quartiles 0.000 / 0.000 / 0.001, p90 0.004, >= 0.5: 21 (1.5%)
- pairs kept per floor, cloud / local: 0.1: 1406 / 38, 0.3: 417 / 29, 0.5: 40 / 21, 0.7: 3 / 18, 0.9: 0 / 11
- expected-link pairs kept per floor, cloud / local: 0.1: 37 / 15, 0.3: 24 / 10, 0.5: 11 / 8, 0.7: 1 / 8, 0.9: 0 / 7 (of 37)

| expected link | cloud scores | local scores | local >= 0.5 |
|---|---|---|---|
| E1 | 0.54..0.61 (n 3) | 0.39..1.00 | 2/3 |
| E2 | 0.39..0.55 (n 3) | 0.21..0.94 | 2/3 |
| E3 | 0.26..0.39 (n 6) | 0.00..0.01 | 0/6 |
| E4 | 0.66..0.66 (n 1) | 0.99..0.99 | 1/1 |
| E6 | 0.53..0.71 (n 2) | 0.99..1.00 | 2/2 |
| E7 | 0.20..0.30 (n 6) | 0.00..0.00 | 0/6 |
| E8 | 0.34..0.51 (n 4) | 0.01..0.29 | 0/4 |
| E9 | 0.40..0.54 (n 6) | 0.04..0.91 | 1/6 |
| E10 | 0.34..0.50 (n 4) | 0.00..0.06 | 0/4 |
| E11 | 0.27..0.28 (n 2) | 0.00..0.00 | 0/2 |
