# Memory: understand a person and remain open to correction

Remembering a sentence is not understanding a person. Rigorous personal understanding explains its evidence, limits its context, predicts observable choices and revises when counterexamples appear.

## From interaction to revisable understanding

```sai-flow
memory
```

This is a conceptual model, not an implemented Personal Understanding Engine. The loop means new evidence changes hypotheses. Confirmation is not permanent truth, and silence is not confirmation.

## Separate observation, hypothesis and confirmation

| Layer | Preserve | Boundary |
| --- | --- | --- |
| Longitudinal observation | Source, date, context, original statement, action and outcome | An AI recollection is not original evidence; retelling an event does not make it independent |
| Personal hypothesis | Contextual if–then rules, supporting evidence, counterexamples and alternatives | Work behaviour does not establish a whole personality; do not invent psychological causes |
| Explicit confirmation | Which statement the person confirmed, when and in what context | Confidence, repetition and lack of objection are not confirmation |
| Uncertainty | Gaps, conflicts, time validity and testable predictions | Keep explanatory, predictive and causal support distinct |
| Dynamic revision | New evidence, reasons, superseded versions and history | Do not silently overwrite history or freeze a person into an old label |

Ask a discriminating question when the answer matters to a real recommendation. Compare future choices with predictions. A counterexample may reveal a different context, changed priorities or a wrong hypothesis. People should be able to inspect, correct, reject or delete manageable inferences. This model does not authorize sensitive inference or manipulative personalization.

## What the original session contributes

The original “AI理解個人理論” session was retrieved successfully. It proposed idiographic study, CAPS situation–response patterns, value tradeoffs, narrative identity, personal constructs and Bayesian preference updating as research directions. This page extracts engineering requirements, not unverified research statistics or the session’s personal analysis of the Owner as universal Sai logic.

For example, a fictional person may launch quickly during experiments but polish work that represents professional credibility. A testable hypothesis is “quality thresholds depend on stage and risk,” rather than a perfectionist label. Link each supporting event, retain contrary cases, record the next prediction and its conditions, and seek explicit confirmation while remaining open to revision. This example is not the Owner’s profile.

## How existing Sai memories form

Runtime History stores events, Outcome stores feedback or results, and MemoryRecord stores experience. They are distinct. The current learning.py rules are:

1. A trustworthy, durably COMPLETE run plus an Outcome can produce a CASE, always OBSERVED.
2. At least two independent similar runs in the same Workspace, outcome direction and capability produce a PATTERN CANDIDATE. Two CASEs from one run count once.
3. A PROCEDURE requires explicit creation and remains CANDIDATE. Only the person can confirm or reject PATTERN / PROCEDURE; automatic CONFIRMED is forbidden.
4. A daily REFLECTION has no run and does not automatically enter this learning path. An explicitly requested review CASE uses its date as its independence key.

Personal Context origin distinguishes DECLARED from INFERRED. MemoryRecord OBSERVED is a lifecycle status. Experience does not become a declared fact automatically. The Self document is a read-time projection; generated narrative sentences cite settled confirmed items. Correction uses supersede, retaining the change history.

## Implementation versus research direction

Existing rules support traceable CASEs, candidate patterns and human confirmation. They are not a complete psychological hypothesis store or calibrated prediction system. This change adds no sensitive inference, personality score, automatic promotion or model training. Future acceptance should measure prediction in new contexts, individual specificity, traceability, contextual explanation and correction. Feeling understood alone does not establish accuracy.

## Daily recall and use

Daily recall selects at most one active highlight not recalled for at least 14 days: plan-related first, then unarchived, then oldest. It makes no model call. The first USED, NOT_USED or NOT_NEEDED answer wins; NOT_NEEDED deletes that highlight. PERSONAL prompts carry at most 3 CASEs, 2 PATTERNs and 1 PROCEDURE; rejected items stay out and candidates remain evidence rather than facts.

## Implementation references

Compared on 2026-10-28 against main ac358d6: SPEC self_document, daily_sync and memory contracts; sai/runtime/learning.py, memory.py, daily.py and personal_context.py. CURRENT_STATE remains canonical. Legacy sai/core MemoryManager / LearningEngine are not on the runtime path. See [Personal Context](../02-how-sai-works/personal-context.md) and [Trust and integrity](../03-architecture/trust-integrity.md).
