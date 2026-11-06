> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# SAI-UX-005 independent source review

Date: 2026-10-13, Asia/Taipei. Review role: independent engineering peer review. **Not Chief Architect acceptance, Owner acceptance, or FINAL PASS.**

Scope: read-only audit of `ui/src/features/knowledge-universe/adapter/relationshipExplorer.ts`, `relationshipDemo.ts`, additive presentation fields in `adapter/types.ts`, and `ui/scripts/check-relationship-explorer.mjs`. The React workspace was still being built and was deliberately excluded. No backend, Knowledge, Source Trust, canonical document, generated bundle, Owner data, runtime, Notion, or Git mutation was performed by this reviewer. Only this report is written. Root owns repairs and session logging.

## Result at the reviewed snapshot

**Changes requested: two source defects reproduced.** The existing script passes **105 assertions**, but the additional malformed-reference and undecided-lifecycle probes below fail the intended exclusion contract. The assertion count is not a count of distinct scenarios or a coverage measurement.

Reviewed SHA-256 snapshots:

| File | SHA-256 |
| --- | --- |
| `adapter/relationshipExplorer.ts` | `3061f026f6465b699df3980062bbf304de0aec6dc6664c1df91ae5f6d73b1a8b` |
| `adapter/relationshipDemo.ts` | `acd0faed4f72c4ffa4e96b41ca08735d3780a90ec6ac5b5a772960458c54c4e4` |
| `adapter/types.ts` | `43d480027db533c88f43d1f17007cdc5483f423ebbb2c47f9218f6da33daf1e8` |
| `ui/scripts/check-relationship-explorer.mjs` | `ac27b9c99bc87e63b04137af7c91e59638dfd2708b3726e108dcec1a1c9dd825` |

Line references below belong to these snapshots; implementation is concurrent and later repairs must be checked against their actual source.

## Findings

### [P1] Unresolved Claim endpoints bypass attribution validation without the `concept.` prefix

Location: `relationshipExplorer.ts:116–119`, with the resulting `validProof` assignment at line 132. The adapter only reports a missing Claim endpoint when its string starts with `concept.`. Stable ID prefixes are a convention, not a canonical validity requirement: `sai/knowledge/validator.py:74–82,92–94` checks every present Claim subject/object reference against all known IDs and explicitly treats prefixes as a soft convention. Canonical `Claim` fields are optional generic string references (`sai/knowledge/models.py`, class `Claim`), and cross-scope reference resolution remains OPEN (`SPEC.yaml:808–810`, ADR-022).

Reproduction with a cloned synthetic bundle, using only in-memory transpilation:

```js
const broken = structuredClone(relationshipDemoBundle)
broken.claims[0].subject_ref = 'not-an-existing-object'
evidenceForClaim(broken, 'claim.mock.common')
```

Actual: both `evidence.mock.common_video` and `evidence.mock.common_article` return `validProof: true`, `issues: []`. The same outcome occurs when the subject is a compound key from `workspace.mock-other`, or the subject is `scarcity` and two Concepts carry that same non-prefixed ID. The duplicate is removed from the Concept index, yet its Claim Evidence rows still pass. The current script tests a missing `concept.mock.absent` endpoint (lines 130–131), duplicate prefixed IDs (133–136), and cross-scope *Relation* endpoints (106–108), so all 105 assertions pass despite this gap.

Impact: an unresolved, ambiguous, or unsupported cross-scope Claim endpoint can count as complete recorded attribution. This is not an external truth check, but it is a false completeness claim for the recorded path.

Required repair: validate every non-null/non-empty Claim endpoint against a unique bundle-local object index, preserving legitimate non-Concept endpoints instead of enforcing a new naming/type contract. Ambiguous, missing, or unsupported compound refs must produce a diagnostic and exclude the row from complete attribution. Add regressions for non-prefixed missing IDs, non-prefixed duplicate IDs, and a Claim endpoint containing another scope's tuple key.

### [P2] Canonical undecided `OBSERVED` lifecycle is admitted as ordinary Knowledge

Location: `relationshipExplorer.ts:57,75–76`; callers at lines 98–102,116–118,139–145,154–165,175–176,180–183. The exclusion set covers `CANDIDATE`, `PROPOSED`, `PROVISIONAL`, and `REJECTED`, but omits `OBSERVED`. Sai's canonical lifecycle is `CANDIDATE / OBSERVED / CONFIRMED / REJECTED` (`SPEC.yaml:935–940,1512`), and both `CANDIDATE` and `OBSERVED` are undecided (`SPEC.yaml:1561–1572`; `sai/vocabulary.py:33–40`).

Reproduction:

```js
const undecided = structuredClone(relationshipDemoBundle)
undecided.concepts[0].status = 'OBSERVED'
delete undecided.concepts[0].metadata.candidate
searchConcepts(undecided, '')
evidenceForClaim(undecided, 'claim.mock.common')
```

Actual: the OBSERVED scarcity Concept remains in normal search and source association results, and both common Evidence rows return `validProof: true`, `issues: []`. The current negative checks cover a `CANDIDATE` focus and `metadata.candidate: true` only (script lines 73–75,127–129).

Additional governance coverage gap: changing the common Claim's own status to `CANDIDATE` also leaves both rows `validProof: true`, `issues: []`; `claimEvidence` does not inspect Claim lifecycle. This is a cloned Bundle input probe, not a claim that runtime Candidate records are currently merged into the static Bundle. Runtime Candidate integration was outside this source audit.

Required repair: include `OBSERVED` in undecided Concept exclusion and exercise all canonical lifecycle tokens. Decide and consistently implement the same exclusion for explicitly undecided/rejected Claim records entering this prototype, while preserving the separate recorded attribution/authority/adoption meanings. No backend lifecycle or canonical schema change is needed.

## Verified behavior and meaningful checks

Command executed directly from `ui`, with no npm lifecycle scripts:

```text
node scripts/check-relationship-explorer.mjs
Relationship Explorer: 105 checks PASS (pure adapter; explicit MOCK fixtures; seed read-only; no runtime/model calls).
```

The script creates compiled modules only in its exact temporary directory, reads the existing generated seed without regenerating it, compares its bytes before/after, and removes only its validated temporary directory. Additional probes transpiled the two modules into memory and operated on `structuredClone` MOCK inputs; no extra fixture/output files were written.

Source inspection and executed assertions establish:

- Tuple-encoded entity keys include scope kind, scope ID, bundle ID, and local object ID; delimiter collisions are avoided. Missing scope stays null rather than gaining a default Workspace. Proof rows fail for absent/blank/forbidden scope. Duplicate IDs across the indexed object collections never resolve by first match.
- One/two-hop discovery terminates on cycles through visited distances, remains within the chosen eligible subgraph, retains recorded Relation direction, and reports exact omitted node/edge counts. Returned nodes have an absolute cap of 18, and no returned edge has a hidden endpoint. The cap bounds returned presentation size; the implementation still scans all eligible Relations during traversal and has no independently measured large-graph work budget.
- Search normalizes Unicode width/case and supports recorded aliases and the human locale overlay. Domain/source/query filters constrain traversal; an excluded focus returns no unrelated graph.
- Concept `source_refs` can produce source association with zero Claims/Evidence. They do not manufacture SUPPORTS Evidence. Claim attribution uses matching Evidence `claim_ref`, an actual Source reference, and the recorded stance. SUPPORTS, CHALLENGES, QUALIFIES, and NEUTRAL remain distinct; unrecognized stance and missing Source/Evidence never pass `validProof`.
- The two pre-existing seed mismatches are excluded **for the Claim that incorrectly lists them**: `claim.scarcity_purchase_intention` → `evidence.personal_flash_sale_mixed` and `claim.manipulation_reduces_trust` → `evidence.review_challenges_broad_scarcity`. Each Evidence retains its original `claim_ref`; its matching attribution to the other Claim remains available. No seed repair was performed.
- Raw Relation status, strength, and confidence are returned independently. Missing confidence stays absent, null stays null, and strength 0.72 is not substituted for confidence. Unknown raw status is preserved and diagnosed; missing notes and absent Belief are not synthesized.
- Demo source titles, notes, transcript/article content, and locale overlays explicitly say MOCK. Synthetic Sources have null URI and recorded authority UNKNOWN; the unavailable video has no fabricated transcript. UNKNOWN source authority is retained even for a complete textual attribution: `validProof` means recorded-reference completeness, never truth, external verification, independent corroboration, or human adoption (`SPEC.yaml:1717–1724`).
- Both adapter modules have only type imports and pure object/array operations. No runtime/provider/storage seam is present. The script intercepts `fetch` and deep-freezes the base input/locale fixtures; repeated calls preserve the base structural snapshot. The interception is a fetch guard, not a general OS/network sandbox; absence of other I/O is also supported by inspecting the entire small adapter modules.
- `types.ts` keeps optional presentation metadata and raw string/null fields. It does not change canonical Python schemas or invent mandatory authority/confidence fields. Runtime adoption fields remain separate from Relation/Evidence epistemic fields.

## Limits and handoff

This audit does **not** verify UI rendering, keyboard/touch/focus behavior, narrow-screen layouts, graph/List parity, React Flow accessibility, state changes on returning through the hierarchy, adoption copy in the mutable UI, or runtime Candidate handoff. Root's UI/brower verification must cover those after the component is ready. The pure harness uses `transpileModule`, so it does not replace semantic TypeScript checking or a full UI build. No provider, Owner `:8787`, runtime server, extraction, ingestion, prebuild, Knowledge export, or external-source acquisition was invoked.

The defects were sent to root as soon as identified. Root owns implementation repairs, re-verification, canonical state/log updates, and the authorized stop after SAI-UX-005. This report establishes an internal source-review result only.

## Repair recheck — appended 2026-10-13

**P1 RESOLVED; P2 RESOLVED within the listed source-review scope.** The original 105-assertion baseline and failing reproductions above are retained as historical observations. This recheck does not broaden the audit or grant Chief Architect/Owner acceptance or FINAL PASS.

Frozen repaired snapshots:

| File | SHA-256 |
| --- | --- |
| `adapter/relationshipExplorer.ts` | `4054958af2e6fe4466613723a7bbc9278d2c4c3a69c928991c28e998ed71c836` |
| `ui/scripts/check-relationship-explorer.mjs` | `be9ffa68486836fac3cbd224735cede708bc4898df74196aca0afee2c3d860fb` |

Executed directly from `ui`, with no prehooks/export:

```text
node scripts/check-relationship-explorer.mjs
Relationship Explorer: 147 checks PASS (pure adapter; explicit MOCK fixtures; seed read-only; no runtime/model calls).
```

The repaired endpoint check uses the unique index across all bundle object collections (`relationshipExplorer.ts:81–94,118–123`). Each original P1 probe now preserves its two inspectable Evidence rows but returns `validProof: false` with `MISSING_ENDPOINT` carrying the exact unresolved ref: arbitrary missing ID, foreign scope tuple, and duplicate non-prefixed ID. A unique arbitrary Concept ID and a legitimate unique Source endpoint both remain valid, confirming that the repair does not invent a Concept-only endpoint contract or a mandatory prefix. The added harness vectors are at lines 156–177.

The undecided set now includes `OBSERVED` and `UNCONFIRMED` (`relationshipExplorer.ts:57`). The original OBSERVED probe is excluded from ordinary search, source association, neighborhood, and Concept Claims, and its Evidence rows fail complete attribution with `UNCONFIRMED_CONCEPT`. Explicitly undecided Claim status now adds `UNCONFIRMED_CLAIM` at line 117; the original CANDIDATE Claim probe returns both rows with `validProof: false` and that diagnostic. The harness exercises six exclusion tokens for Concept discovery/attribution and Claim attribution at lines 138–150. Its CONFIRMED positive control retains UNKNOWN Source authority at lines 152–154.

An additional independent, in-memory re-run of the original probes and the legitimate-endpoint/adoption controls passed **20 assertions over 8 cloned MOCK input cases**. All eight inputs were deep-frozen and structurally unchanged after calls. This used in-memory `transpileModule` loading only; it wrote no fixture or output file. No runtime, provider, Owner `:8787`, canonical, Notion, or Git action occurred.

Remaining limits are unchanged: this is a focused repair recheck of the two listed source findings, not a new broad audit, semantic TypeScript build, UI/browser verification, or runtime Candidate integration test. Root owns those remaining checks and final session records.
