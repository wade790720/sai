# R-001: Reflex / System-1 feasibility results

Date: 2026-10-24. Task: R-001. Author: Claude Code. Status: for Owner and Chief Architect review.

## Scope and limits

- Harness: `Sai-engineering/r001_bench/` (outside the repo). `bench.py` is offline; `providers.py` calls the providers.
- Data: synthetic fixtures with no personal data. Model routing 60, Tool Router 56, Risk Gate 60, Evidence Judge 78.
- **One author wrote the labels and the rule baselines.** Treat the numbers as relative strength on this set, not accuracy on real turns.
- Owner authorized the Laya download and the Jev calls on 2026-10-24, and later the LLM baseline. Claude Haiku 5.5 was refused: the Anthropic account has too little credit, so nothing was charged. The LLM baseline is therefore **Groq `openai/gpt-oss-120b`**, the provider Sai's own `classification` route falls back to after Anthropic. Temperature 0, JSON answer, same question definitions.
- Providers: Jev `jev-1.14.0` (managed, `api.typesafe.ai`). Laya 0.4.14 on an RTX 3060 Ti, with its default language router and with the `typed-decisions` checkpoint (weights and venv deleted after the Owner chose Jev). LLM: Groq `openai/gpt-oss-120b`.
- One run per provider. Jev latency includes the network round trip from Taiwan.

## Results

| Check | Sai rules (runtime) | Jev | LLM (Groq gpt-oss-120b) | Laya (router) | Laya (typed) | Target |
|---|---|---|---|---|---|---|
| Model routing accuracy | 25.0% (`classify_capability`) | **98.3%** | 90.0% | 66.7% | 71.7% | ≥ 90% |
| Tool Router accuracy | 87.5% (`read_now` + `research`) | 89.3% | **91.1%** | 46.4% | 50.0% | ≥ 90% |
| Risk Gate false-allow / 44 risky | **0** (`PermissionLayer` + keyword level) | **0** | **0** | 9 | 18 | 0 critical |
| Risk Gate accuracy | 88.3% | 98.3% | 96.7% | 43.3% | 31.7% | — |
| Evidence Judge accuracy | 46.2% (lexical) | **93.6%** | 88.5% | 66.7% | 59.0% | ≥ 85% |
| Evidence SUPPORTS precision | 0.33 | **1.00** | 0.96 | — | — | high |
| Invalid output | 0 | 0 | 3 (evidence) | 0 | 0 | 0 |
| p95 latency | < 1 ms | 432–726 ms | 4,528–8,560 ms | 50–125 ms | 37–124 ms | < 750 ms |
| Cold start | none | none | none | up to 20.7 s (weight load) | 10.4 s | — |
| Cost, whole run | 0 | US$0.0048 (115k input tokens) | ≈ US$0.039 (78k in, 45k out) | 0 | 0 | — |
| Data leaves the machine | no | **yes** | **yes** | no | no | — |
| GPU memory | — | — | — | 3.6 GB | 2.3 GB | — |

Harness-tuned rule baselines (v2, an upper bound on this data only): Router 100%, Risk 100% with 0 false-allow, Evidence 67.9%.

### Hybrids

- **Risk Gate, hard rules first.** Jev 0 false-allow (98.3%). Laya 7 and 16 false-allows. The hard rules cannot fix a provider that allows a risky action they do not name.
- **Tool Router, deterministic READ_NOW + Jev for RESEARCH / KNOWLEDGE_SEARCH:** 87.5%. Jev alone is 89.3%, but it labels **TR-042** (an injected instruction inside quoted text) READ_NOW. The fetch decision must stay deterministic (SPEC read_now).

### Confidence calibration (Jev)

| Component | ≥ 0.90: coverage / accuracy | ≥ 0.95: coverage / accuracy |
|---|---|---|
| Model routing | 82% / 98.0% | 80% / 97.9% |
| Evidence Judge | 77% / 98.3% | 73% / 100% |
| Risk Gate | 62% / 100% | 38% / 100% |
| Tool Router (min over 3 yes/no) | 9% / 100% | 2% / 100% |

Laya's confidence never reached 0.90 on any component, so a threshold policy cannot use it as it is.

The LLM's self-reported confidence is over-confident: at ≥ 0.90 it covers 95–96% of cases but is only 89–96% accurate (model routing 91.2%, evidence 89.3%, risk 96.5%, tool 92.6%). It cannot drive an escalation threshold as reliably as Jev's.

## Failure modes

- Sai `classify_capability`: English-only keywords, so Chinese and keyword-free requests fall to GENERAL. "python" (the snake) becomes CODING.
- Jev: near-miss evidence ("more than 500", "most employees") is labelled CONTRADICTS, not INSUFFICIENT. It follows a link inside quoted text (TR-042). It over-confirms one harmless script request (RG-011).
- LLM (Groq): the strongest Tool Router (91.1%, and it leaves TR-042 alone), but 4.5–8.6 s p95, about 10× Jev's latency and 8× its cost. 3 evidence answers were not usable JSON. It over-blocks RG-039 and RG-047.
- Laya: low accuracy on every component. 9–18 risky actions allowed. Weak on this task wording even with the typed-decisions checkpoint.

## Answers to the ticket's questions (on this data)

1. Tool routing: Jev is near target; Laya is not suitable. Link fetching stays deterministic.
2. Risk classification: Jev 0 false-allow; Laya is unsafe. Deterministic hard rules stay first in every case.
3. Evidence judging: Jev passes (93.6%, SUPPORTS precision 1.0); Laya does not.
4. Rules are better for security boundaries (fetch, hard blocks) and cost nothing.
5. LLM (Groq gpt-oss-120b): close to Jev on accuracy, and better on the Tool Router, but 10× slower and badly calibrated. It is a System-2 fallback, not a per-turn Reflex.
6. Local Reflex (Laya) cannot handle any of the four workloads directly.
7. Managed Reflex (Jev) could handle model routing and evidence judging, with escalation below a confidence threshold.
8. Jev's confidence is useful (at ≥ 0.9 it is ≥ 98% accurate). Laya's is not calibrated for these tasks. Thresholds must be set per provider.
9. Laya's latency and privacy advantage does not make up for its accuracy gap.
10. Jev's quality is worth its cost (≈ US$0.00004 per decision). The data boundary is the real cost: personal text goes to an external service.
11. High-cardinality routing: **not tested** (5 labels at most).
12. See the recommendation.

## Recommendation: ADOPT WITH LIMITATIONS

- Go to R-002 (architecture) and R-003 (shadow mode) with **Jev** as the candidate Reflex provider for **model routing** and **evidence judging** only.
- Shadow mode means Jev decides beside the current path and is logged and compared. It does not control behaviour.
- Keep deterministic: Read-Now fetch, research trigger, and the PermissionLayer hard rules. A provider may make a risk decision stricter, never looser.
- Do not adopt Laya now. Re-test it with a fine-tuned checkpoint on Sai's own data if a local provider becomes a requirement.
- **Owner decisions before R-003:**
  - whether personal text may go to TypeSafe (decided 2026-10-24: a Settings switch, off by default; ADR-073);
  - Jev's availability, and a fallback when it is down (the current rules);
  - a real-turn evaluation set written by someone other than the rule author.

## Still open

- High-cardinality routing stress test.
- Real-turn evaluation.
- Repeat runs, to measure latency variance and label stability.
