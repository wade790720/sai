# Domain placement and plain names with Jev — design note

Date: 2026-10-24. Task: DOMAIN-REFLEX-001. Author: Claude Code. Status: Owner approved 2026-10-24 (both data boundaries as written; API only).
Builds on: R-001 (`docs/reports/2026-10-24-r001-reflex-results.md`) and Reflex shadow mode (`sai/runtime/reflex.py`).

## 1. What changes

| Part | Today | After this task |
|---|---|---|
| Placement | `DomainFormationService._place_shared` links the Concepts and Domains of one run (conversation: every pair; source: each Concept to its own Domain). Label support uses token overlap (`_matching_knowledge_ref`). | Unchanged. Beside it, Jev answers one yes/no per active Domain. The result is logged with `accepted=false`. |
| Names | `label` = user-named signal or a source CONCEPT title, so names are often academic (認知工程與系統設計). | `label` stays the stable internal key. A new `display_name` is shown when the person confirmed one. Sai's model proposes 3 names; Jev picks one or rejects them; the person confirms. |

Nothing writes a placement, a label or a lifecycle change on its own. WORLD-001D stays true: no Domain and no name is ever auto-confirmed.

## 2. Data boundary (Owner decision needed)

Two new Settings switches. Both are off by default and are separate from the existing `jev_shadow` switch.

| Switch | What leaves the machine | To whom | Kept locally |
|---|---|---|---|
| `jev_domain_shadow` (placement) | Each new Concept's title and content (max 1,200 characters), plus every active Domain's label and description. | TypeSafe (Jev) | A hash of the Concept, the Domain ids, the yes-probability per Domain, both placements, latency. No text. |
| `domain_names` (names) | One Domain's label and description, plus up to 5 titles of its placed Knowledge. | The person's configured model provider (same router call as other Sai features), then the 3 proposed names to TypeSafe (Jev). | Nothing until the person confirms. The API returns the 3 names and Jev's verdict; only the confirmed `display_name` is saved. |

Knowledge content is more sensitive than a chat line: it can hold whole source passages and personal notes. That is why placement has its own switch. Name suggestion runs only when the person asks for it, on one Domain at a time.

## 3. How the shadow decision works

- Trigger: after formation in a conversation turn and after a source-growth pass. One shadow request per new CONCEPT.
- Request: `state = {knowledge: {title, content}, domains: {d1: "label — description", ...}}`. One `noul` question per Domain: "Is this knowledge meaningfully relevant to <Domain>?" All questions go in one request.
- Decision: placed in Domain *d* only if `p_yes(d) ≥ 0.90`. Below that, the pair is unplaced. 0.90 is R-001's calibrated threshold.
- Baseline: the Domain ids the current path placed this Concept in, in the same pass (often none).
- Queue, failure and drop handling: the existing `ReflexShadow` background worker. A Jev failure is a record, never an error in the turn.

## 4. High-cardinality risk

R-001 tested at most 5 options per question. This design avoids one large `choice`: each Domain is its own yes/no question. The risk moves to other places:

1. **Many questions in one request.** Not tested. Long requests may lose accuracy on later questions or take longer. Cap: 24 active Domains per request. Above the cap, the shadow request is skipped and logged with `error: too_many_domains` (no partial answer that looks complete).
2. **Low confidence on yes/no.** In R-001, three yes/no questions together reached ≥ 0.90 on only 9% of cases. Here each pair is judged alone, but many pairs may still fall below 0.90 and stay unplaced. The log shows how many.
3. **Similar Domains.** Two Domains with near names will both get a yes. Placements are many-to-many, so this is allowed, but it inflates "agreement" against a baseline that places in one.

## 5. How agreement is measured

Per Concept, compare two sets of Domain ids: Jev (`p_yes ≥ 0.90`) and baseline.

- **Pair agreement:** over all (Concept, Domain) pairs asked, the share where both say placed or both say not placed.
- **Jev-only and baseline-only counts:** pairs one side placed and the other did not.
- **Coverage:** the share of pairs with `p_yes ≥ 0.90` or `p_yes ≤ 0.10` (a confident answer either way).
- **Latency by Domain count**, to check point 4.1.

The baseline is weak (same-run linking and token overlap), so agreement is not accuracy. Before any switch from shadow to real placement, the Owner labels a sample (about 50 pairs, mostly the disagreements) and that sample decides. A small script reads `reflex/shadow.jsonl` and prints these numbers; the UI does not show them in this task.

## 6. Plain-language names

1. The person asks for names on one Domain (API: `POST /v1/world/domains/{id}/name-suggestions`).
2. Sai's model router proposes 3 names. Rules: 2–6 Chinese characters, everyday words, no jargon. Sai drops any name that breaks the length rule.
3. Jev gets one yes/no per name: "Would a general reader understand what this group is about?" Jev's pick is the highest `p_yes ≥ 0.90`. A name below 0.50 is shown as "may be unclear". If Jev is off or fails, the names are shown without a pick.
4. The person confirms one name, edits it, or dismisses (API: `POST /v1/world/domains/{id}/display-name`). Only this step writes `display_name`.
5. `label`, `normalized_label`, ids and placements do not change, so formation and every placement keep working.

## 7. Scope limits

- API and Settings switches only. The Domain screen does not show suggestions or `display_name` in this task (follow-up).
- Tests use a fake provider and a fake model; no network.
- ADR number: This work uses ADR-074 (main: ADR-071 query rewrite, ADR-072 Google Drive, ADR-073 Reflex shadow).
