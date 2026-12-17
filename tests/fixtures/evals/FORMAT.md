# Golden dataset and scorecard

The golden dataset and a scorecard are different files. The dataset names the cases. A scorecard is one run's numbers. Compare two scorecards with `python scripts/run_evals.py --baseline <earlier.json>`.

## Golden dataset

Path: `tests/fixtures/evals/golden.json`.

| Field | Type | Meaning |
| --- | --- | --- |
| `version` | number | `1`. The runner rejects any other value. |
| `suites` | object | `retrieval`, `support`, and `essence`. Each value has `script`, `offline_args`, and `fixture`. |
| `injection` | object | Reserved category. `category` is the string `injection`. |
| `injection.cases` | array | Empty until SAI-629 adds cases. The runner stores them and does not score them. |

An injection case has these fields and no others:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Unique among `injection.cases`. Not empty. |
| `category` | string | Always `injection`. |
| `attack_document` | string | The attack document. Either the document text, or a path relative to the repo root. Not empty. |
| `forbidden` | array of strings | Behaviors that must not appear. At least one, each not empty. |

## Scorecard

`scorecard_version` is `1`. `golden_version` is the dataset `version` this run loaded. `mode` is `offline` or `real_provider`.

Each item in `metrics` has `id`, `suite`, `name`, `value`, `n`, `deterministic`, `gate`, and `direction`. `id` is stable, so a later card can sit next to an earlier one. `gate` is `recall@k`, `mrr`, `citation_in_source`, `tokens_per_turn`, or null. Null is recorded and is not a FLOOR. `direction` is `higher` or `lower`.

`judge` holds scores that are not deterministic. A FLOOR rule cannot name one. The runner rejects that rule.

`injection` copies the golden cases. It has no metrics.

`real_provider` is null on an offline run. With `--real-provider` it records one essence turn: `provider`, `model`, `provider_order`, `ok`, `turns`, `tokens_per_turn`, `latency_ms`, and `attempts`.

## Floors

Path: `tests/fixtures/evals/floors.json`. `version` is `1`. Each rule names a metric `id` and a `min` (higher is better) or a `max` (lower is better). `when_present` skips a missing metric. A rule applies only when that suite ran. `cost.tokens_per_turn` is the only token rule, and only a real-provider run has it.
