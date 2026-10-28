# SAI-ROUTER-PINNING-025 — executor security verification

Owner authorization: strict provider pinning, PR #27 update, conditional linear integration and Issue #25 closeout. Scope: Router #25, its direct caller guard, regression tests and documentation. Code fix: `4489c6b68c2abf0acd544f2060ef68a56bc79950`.

## Result and verification roles

PASS — executor engineering verification. All local required checks pass; integration remains conditional on the exact pushed PR head passing GitHub CI and main still being a fast-forward target.

These are this Codex Executor's results, independently re-executed against the earlier executor's PR. A second isolated checkout was also used by the same Executor. This is **not** an independent Chief Architect review or Owner product acceptance. No real-model acceptance was performed or authorized.

Merge and final-main evidence belong to [PR #27](https://github.com/wade790720/sai/pull/27) and the post-merge closeout on [Issue #25](https://github.com/wade790720/sai/issues/25). A passing engineering report alone does not prove either merge or product acceptance.

## Current-state checks

- Fetched main: `ff9859eb5fbc741a1dd232048c441f4af88303ec`; Owner checkout clean and at the same SHA before work. PR #27 was draft, head `151d2eaac46099c2f29d83b9ab1f2ecb1c5c831c`. Its test commit was rebased onto current main in an isolated clone.
- GitHub independently confirmed #23 merged at `d62701ca0d0dcd67de4c6ab0426f15a22c5bf32a`, #24 at `9ef0c5cb18616636206eeacaa81b45dadcca0e34`, and #26 at `baa7957eea4cac0a783ba5aa02199c65ed97b8bd`.
- Inspected AGENTS, SPEC, CURRENT_STATE, recent LOG, ADR-077/081/083, OQ-035, Roadmap and the proposed docs-impact checklist. No SPEC conflict: this enforces ADR-077's existing one-model/one-provider promise and the Owner's explicit decision.
- Owner worktrees: main; `proto/knowledge-first-home`; detached `sai-intelligent-library-236b56`. None checked out `test/router-pinning-25` initially. Owner services and real Workspace data were not used.
- Python 3.10.9, pytest 9.1.1, Node 22.23.3, npm 10.9.9. Existing Python dependencies available; existing UI node_modules copied into this isolated checkout. No provider/network package calls were needed for tests.

## Root cause and exact fix

`allow_fallback=False` stopped routing only after a generation attempt. A disabled or unavailable/unconfigured pin executed `continue` before that check, leaving every other provider in `_fallback_chain` eligible to receive the request.

`ModelRouter.generate_request` now intersects the already privacy-filtered chain with `{provider}` whenever a provider is explicitly supplied and fallback is off. The subsequent `only_providers` filter remains an additional intersection. An unknown, missing or privacy-excluded pin is never inserted into the chain. Empty/all-skipped chains return the existing `NOT_CONFIGURED` result; actual adapter and cooldown errors retain their existing contracts.

Caller testing found a second bypass: `SaiCore._finalize` called mock directly in development mode after a pinned router error. Its development rescue now also respects an explicit request provider or the `prefer_mock` pin when fallback is off. This is necessary to satisfy the ticket's prohibition on substituting mock.

The quota observation in the original issue remains corrected: tracked 95%/expiry switching runs only with multiple models and fallback enabled. Fallback off retains one model and no early quota switch. A provider's actual `QUOTA_EXHAUSTED` result is returned, with no next model/provider. Existing cooldown skips make zero generation calls.

## Caller compatibility

| Caller | Routing contract and outcome |
| --- | --- |
| `ModelRouter.generate` | Forwards pin/fallback unchanged; wrapper regression verifies no bypass. |
| `SaiCore.handle` normal and research synthesis | Request metadata provider, otherwise mock when prefer_mock; runtime allow_fallback. Strict errors stay errors even in development mode. Unpinned development rescue and explicit fallback remain covered by passing controls. |
| `ResearchCoordinator.call` | provider_hint + allow_fallback; unavailable strict pin returns no model result. Direct caller regression records zero other adapters. |
| `librarian.judge` | provider + allow_fallback; unavailable strict pin returns `no_model`, no other adapter. |
| Self document narrative | Pins mock only under prefer_mock, otherwise unpinned; no API change. Existing full-suite coverage retained. |
| Library Reorg / Jobs | Retain consent/grant provider, fallback=False and only_providers; Jobs also names a model. Grant, expiry, source hash, egress host and budget checks unchanged. Dedicated regressions pass. |
| Growth engine, world router, domain naming, essence | No provider pin in these calls; default behavior unchanged. Model override alone still does not pin a provider. |
| Settings probes / vision routes | Direct adapter paths, not the affected fallback loop; unchanged. Existing image consent and declared-route rules retained. |

A caller that depended on an unavailable strict pin silently reaching another company now receives an explicit error. This is the intended compatibility change. The model chain, privacy allowlists, consent vocabulary and grant scope were not widened.

## Negative and isolation evidence

| Test stage | Result |
| --- | --- |
| Original PR tests, before fix | 2 passed, 2 strict xfailed |
| Original tests with `--runxfail`, before fix | 2 failed, 2 passed; both failures recorded a mock call after the openai pin was skipped |
| Final ordinary regressions (no xfail) | 47 passed |
| Second isolated checkout, same Executor | 47 passed |
| Remove only Router pin intersection in second checkout | 15 failed, 32 passed, as expected |
| Remove only Core development-rescue guard | All 5 strict Core cases failed, as expected; 42 deselected |

Every synthetic cloud, local and mock adapter records its actual generation entry point. The trace plugin records only adapter/model names, never prompt text or secrets. Disabled, unavailable, missing, unknown, privacy-excluded, ineligible and cooling pins record zero generation calls. Every returned error code and an exception record only the pinned adapter. Enabled fallback records the permitted alternate adapter. Explicit restrictions, including an empty allowlist and a disjoint pin/allowlist, cannot widen the chain.

## Commands and results

| Command | Result |
| --- | --- |
| `python -m pytest tests/test_router_provider_pinning_25.py -q` | 47 passed |
| Same test file, `-p pinning_trace -vv` (external evidence-only plugin) | 47 passed; adapter invocation JSON captured |
| `python -m pytest tests/test_router_provider_pinning_25.py tests/test_model_chain_001.py tests/knowledge/test_library_reorg.py tests/knowledge/test_library_jobs.py -q` | 106 passed |
| `python scripts/validate_docs.py` | PASS |
| `python -m pytest -q` | 3333 passed, 1 skipped in 1265.62 s; two later-added compatibility controls also pass in the final 47-case and 106-case runs (production code unchanged during the full run). |
| `npx vitest run src` (`--no-install` to use existing packages) | 37 files, 215 passed |
| `npx vite build` (`--no-install`) | PASS |
| `python scripts/build_docs_bundle.py` | PASS; generated bundle committed |
| `git diff --check` and final diff review | PASS; only ticket code/tests/docs |
| GitHub candidate-trace CI on final PR head | Required on the final pushed PR head before integration; the exact head/check URL is recorded in the Issue #25 post-merge closeout. |

The initial restricted Windows runs encountered OS permission failures on temporary atomic replacements and localhost connections. The isolated retry set TEMP/TMP and PYTEST_ADDOPTS `--basetemp` under this ticket's evidence directory and allowed ephemeral localhost test servers. Sai's conftest protection stayed installed: temporary SAI_ROOT, removed credentials, no real data/config writes and no model egress. No test opt-in for real providers was enabled. These environmental failures were retained in evidence, not treated as product passes.

An early test helper used ProviderSettingsStore.update with an invalid positional argument; corrected to `enabled=False` before acceptance runs. Vite's existing chunk-size/plugin-time warnings and the installed pyreadline3 destructor warning do not change the successful command exit codes.

## Docs impact checklist (ticket use only)

1. **Atlas IDs:** `atlas.models.router`, `atlas.models.chain`; `atlas.governance.http` indirectly through existing error/consent surfaces. Core finalization is additionally affected (`sai/runtime/core.py`); no established Atlas ID for it was found in this checkout. No Atlas implementation or registry was created.
2. **Handbook projections:** zh-TW model-router and sources-library, en sources-library, developer repository-map updated.
3. **Roadmap:** existing model-router node records this ticket and the strict pin guarantee. Existing capability maturity and product acceptance are not promoted by this engineering fix.
4. **CURRENT_STATE:** model-router note records exact behavior, direct caller guard and verification/acceptance distinction.
5. **SPEC / ADR:** `model_chain.allow_fallback` clarified under existing SPEC 0.20 and ADR-077; its one-provider promise is enforced. No historical ADR rewritten; no new capability or global rule. Owner authorization resolves OQ-035.
6. **Languages:** corresponding Library consent boundary wording updated in zh-TW and en; developer explanation added where router code is mapped.
7. **Open questions:** OQ-035 marked DECIDED with the Owner's decision, retaining historical context. No additional unresolved architecture issue found within this ticket.

CURRENT_STATE, ROADMAP, OQ, SPEC and append-only LOG are canonical; handbook and generated bundle project them. `AGENTS.md`, working-with-docs proposal, protected start/vision/architecture/UI governance paths and validate_docs.py are unchanged. The proposed docs-impact check remains proposed globally.

## Did not do / remaining limits

No real or paid provider calls, live quality or billing acceptance, reads/writes of Owner Workspace data, 8787 interaction, service restart, unrelated feature work, Atlas implementation, branch reset, force-delete or bypass of failing merge checks. No authorization or scope widening. Real-provider behavior beyond the adapter contract and independent Chief Architect verification remain unperformed, as required to distinguish roles. Final branch cleanup and safe Owner main synchronization are recorded in the post-merge closeout evidence, after verifying ancestry, worktree usage and a clean fast-forward path.
