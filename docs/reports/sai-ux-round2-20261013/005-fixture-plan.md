> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-ux-round2-20261013\`

# SAI-UX-005 — source / provenance QA fixture brief

**PLAN ONLY — before WORLD-UI-002's internal gate.** No 005 implementation or executable fixtures are created by this brief. All proposed fixture content is **MOCK** and synthetic; no article/video download, transcript service, model call, runtime request, import, or Knowledge mutation is involved. Root owns the implementation gate and acceptance.

## Small positive fixture

Use one in-memory test bundle: `bundle.mock.ui005`, scope `{kind: workspace, id: workspace.mock-ui005}`. Every source title and fixture display includes **MOCK**. Keep it separate from the curated seed and owner data. The fixture represents already-recorded refs; it does not simulate automatic extraction.

| Records | Minimal recorded content |
| --- | --- |
| Sources `source.mock.video`, `source.mock.article` | A synthetic 45-second video and short article about scarcity. Notes contain explicitly MOCK transcript/excerpt locators; URI may be null. Both records are inspectable as source provenance. |
| Source `source.mock.unavailable_video` | VIDEO, **MOCK — unavailable / no transcript**. No Evidence, Concept, or relation refs point to it. Source-first inspection returns no linked Concepts and explains the missing transcript/linkage. |
| Concepts `concept.mock.scarcity`, `concept.mock.purchase_intention`, `concept.mock.trust` | Scarcity has recorded `source_refs` to video/article and recorded `claim_refs` to the two Claims below. Other refs are explicit; no joins by title/text. |
| Claim `claim.mock.common` | MOCK proposition: credible scarcity may increase purchase intention. Subject scarcity; object purchase intention. Its two explicit Evidence refs both have matching `claim_ref` and SUPPORTS stance, one from each Source. |
| Claim `claim.mock.disputed` | MOCK proposition: countdown timers improve trust. Subject scarcity; object trust. Video Evidence SUPPORTS; article Evidence CHALLENGES. Each has a matching `claim_ref`, actual `source_ref`, and its own synthetic summary. |
| Relations `relation.mock.first`, `relation.mock.second` | Scarcity → purchase intention, then purchase intention → trust; recorded types/notes only. First has canonical `status: HYPOTHESIZED`, `strength: 0.72`, absent confidence; second has `status: UNKNOWN`, null strength/notes, recorded confidence 0.25. The second relation has no supporting Claim. No Belief is supplied. |

**Common-view path:** scarcity → `claim.mock.common` → the two matching Evidence records → video/article. Display “two recorded SUPPORTS stances,” not verified agreement or two independent studies.

**Opposite-view path:** scarcity → `claim.mock.disputed` → video SUPPORTS and article CHALLENGES → their Sources. Keep both stances, summaries, and locators visible; do not merge them into one confidence score or let majority/degree decide truth. A Source association edge remains distinct from these Evidence paths.

## Pure adapter assertions and negative variants

Build variants by cloning the MOCK input; no fixture writes to canonical/owner data. Assert returned facts and bounded membership, not incidental layout coordinates.

| Vector | Required assertion |
| --- | --- |
| Common / opposite views | Resolve every step by stable recorded ref. SUPPORTS and CHALLENGES remain separate; source selection can reveal the same records. No synthesized explanation, stance, independence, or Belief. |
| Association without proof | Remove Claims/Evidence from a clone while retaining Concept `source_refs`. Return associated Sources and **zero claim-support proof**. Do not mint a SUPPORTS edge from source association. |
| Unavailable video | Selecting the unavailable Source returns zero Concepts/Claims/Evidence, a truthful unavailable/no-transcript state, and no generated transcript or concept names. |
| Missing / unknown refs | Test missing relation endpoint, absent Evidence ID, absent Source ID, absent scope, null fields, and an unknown stance/status. Preserve diagnostics and raw unknown tokens where useful; never default unknown stance to SUPPORTS, invent an entity, silently merge scope, or crash. Broken paths cannot count as complete source proof. |
| Candidate | Supply a separate MOCK runtime candidate projection using the existing candidate contract. It cannot be merged into the curated canonical subgraph or shown as confirmed proof. Existing candidate review remains separate; the adapter cannot confirm/promote it. |
| Distinct scope identity | Clone the bundle into `workspace.mock-other` using identical local IDs. Selecting the first scope returns only its objects; UI identities include scope/bundle context. Reject or diagnose unscoped/ambiguous lookup and cross-scope traversal; do not invent cross-scope resolution. |
| One / two hops and truncation | At one hop exclude trust reached only via the second relation; explicit two-hop expansion includes it. Add a cycle, repeated paths, and more recorded neighbors than the cap: deduplicate, terminate, preserve direction, report shown/hidden counts, and disclose the cap. No path found is not evidence of independence. |
| No invented confidence | The first relation retains status HYPOTHESIZED, strength 0.72, confidence unavailable as **three independent fields**. Missing/null fields stay missing/null; strength, node degree, source count, or visual tier cannot supply confidence/status. No supporting Claim for the second relation means none is displayed. |
| No mutation / calls | Deep-freeze inputs and compare before/after structural snapshots over repeated selection/filter/hop operations. Intercept fetch/network/command seams to fail if used. No canonical writes, runtime request, extraction, generated note, promotion, or persistence side effect. |

## Existing seed regression — inspect, do not repair

Use the existing seed only as a read-only regression input, visibly marked prototype. Verify these exact inconsistent explicit attributions are diagnosed and excluded from proof **for the Claim listing them**:

| Claim listing Evidence | Evidence | Evidence's own `claim_ref` |
| --- | --- | --- |
| `claim.scarcity_purchase_intention` | `evidence.personal_flash_sale_mixed` | `claim.manipulation_reduces_trust` |
| `claim.manipulation_reduces_trust` | `evidence.review_challenges_broad_scarcity` | `claim.scarcity_purchase_intention` |

A valid matching attribution elsewhere must remain available. Assert the warning identifies both refs and no count, support badge, or connecting path presents the mismatched attribution as valid support. Missing Evidence/Source refs receive distinct unavailable diagnostics. Do not edit the YAML, generated bundle, or existing reader to make the fixture pass.

After the gate, root may authorize new-file adapter/fixture implementation. Minimum evidence: passing pure adapter invariants, existing-seed regression, and root-owned desktop/mobile keyboard/touch inspection of MOCK/common/opposite/unavailable states. This brief is a test plan, not verification that those behaviors already exist.
