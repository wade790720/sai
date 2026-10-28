# SAI-INTELLIGENT-LIBRARY — integration and merge report (2026-10-28)

Executor: Claude Code (claude-opus-5-5). Reviewer: Chief Architect. Final product decision: Owner.

## Outcome: **PASS — INTEGRATED**

#23, #24 and #26 were rebased onto the latest `main` in dependency order. Each passed every gate on its rebased head, and each was merged by fast-forward. **Real-model acceptance is still outstanding** (section 10). Issue #25 stays open for a separate decision.

Evidence labels:
- **[this run]**: executed during this integration.
- **[earlier report]**: taken from earlier executor reports and not re-run here.

## 1. main SHA

| | SHA |
|---|---|
| Initial `origin/main` (fetched at start) [this run] | `7be881a` (11 docs commits past the old PR base `ac358d6`) |
| After #23 [this run] | `d62701c` |
| After #24 [this run] | `9ef0c5c` |
| **Final `origin/main`** [this run] | **`baa7957`** |

## 2. PR by PR [this run]

| PR | Old head | Rebased head | Base | Merge | GitHub |
|---|---|---|---|---|---|
| wade790720/sai#23 | `5f9a7c2` (CONFLICTING) | `d62701c` | `main` | fast-forward `7be881a..d62701c` | MERGED 2026-10-28T02:17:26Z |
| wade790720/sai#24 | `338ffd6` | `9ef0c5c` | retargeted to `main` | fast-forward `d62701c..9ef0c5c` | MERGED 2026-10-28T02:33:51Z |
| wade790720/sai#26 | `c362139` | `baa7957` | retargeted to `main` | fast-forward `9ef0c5c..baa7957` | MERGED 2026-10-28T02:56:33Z |

Method: rebase, force-push the PR branch with `--force-with-lease` against its old head, mark ready, then a plain `git push origin <head>:main`. Git accepts that only as a fast-forward, so history stays linear and the reviewed commit SHAs are kept. This is the same method as the recorded DOCS-MAIN-INTEGRATION-001. Each merge waited for the earlier one.

## 3. Rebase and conflict resolution [this run]

- **Why #23 was not mergeable:** `main` had gained 11 docs commits touching `docs/source/CURRENT_STATE.json`, `docs/source/LOG.jsonl`, `ui/src/generated/docs.bundle.json` and handbook files.
- **`docs/source/LOG.jsonl`** (append-only), one conflict in #23: kept every `main` row, then appended the PR's row unchanged. Checked after each stage: **0 `main` rows removed**; rows added #23: 2, #24: 1, #26: 1. Every row parses as JSON.
- **`ui/src/generated/docs.bundle.json`** (generated), several conflicts: taken from upstream, then rebuilt with `scripts/build_docs_bundle.py`. A rebuild after the rebase differs only in `generated_at`.
- **`CURRENT_STATE.json`, `SPEC.yaml`, `DECISIONS.json`:** merged without conflict. `main` keeps its docs changes. SPEC and CURRENT_STATE move 0.17 → 0.18 → 0.19 → 0.20 in step.
- **Code files:** no conflicts. `sai/runtime/cognition_job.py` and `cognition_worker.py` are not in any diff.
- **Diff inspection:** no secrets (pattern scan of every added line). The only `data/` file is `data/dev/executions.jsonl`, the tracked execution-record mirror written by `scripts/devlog.py`. No other generated or local files.

## 4. Tests [this run]

| Gate | #23 (`d62701c`) | #24 (`9ef0c5c`) | #26 (`baa7957`) |
|---|---|---|---|
| `python scripts/validate_docs.py` | PASS | PASS | PASS |
| `python -m pytest -q -p no:cacheprovider` | 3249 passed, 1 skipped | 3270 passed, 1 skipped | 3288 passed, 1 skipped |
| `npx vitest run src` | 37 files, 210 passed | 37 files, 211 passed | 37 files, 215 passed |
| `npx vite build` | PASS | PASS | PASS |
| `E2E_BASE_URL=http://localhost:5179 npx playwright test e2e/m9-library.spec.ts` (sandbox runtime :8797, scratch root) | 2 passed | 3 passed | 3 passed |
| GitHub `candidate-trace` | pass (2m8s) | pass (2m19s) | pass (2m32s) |
| Working tree after the stage | clean | clean | clean |

**Bare `npx vitest run` (recorded separately; no config changed):** 210 tests pass, but 11 files fail to load. They are the Playwright specs `ui/e2e/*.spec.ts`. Cause: `ui/vite.config.ts` has no `test` block and there is no `vitest.config.*`, so vitest's default pattern collects them, and Playwright's `test()` throws outside its runner. This also happens on `main` `ac358d6`. Suggested fix, for its own ticket: `test: { exclude: [...configDefaults.exclude, 'e2e/**'] }`.

**Timing-sensitive test (fresh, not called resolved):** `tests/test_runtime_chat_001_2.py::test_one_megabyte_of_inline_spans_does_not_fail`.
- Alone, 3 runs: all pass, 3.8–4.4 s per call (limits: 2.5 s for `code_spans`, 10 s for `finalize_citations`).
- It passed in all three full runs above.
- It failed once before under load [earlier report].
- It is still wall-clock sensitive: a known finding, not a fixed one.

## 5. Security and consent checks

**[this run], #23, consent boundary** (named tests in the full run):
- `test_without_consent_nothing_is_sent_or_written` (a bare `true`, another purpose, another provider or another scope is refused; nothing is sent);
- `test_consent_is_for_the_sources_shown_and_one_provider`;
- `test_an_answer_from_another_provider_is_never_used`;
- `test_router_only_providers_never_reaches_another_provider`;
- `test_other_workspace_cannot_see_or_accept`.

**[this run], #24, evidence semantics.**
- `tests/knowledge/test_evidence_labels.py`, 21 tests, including the 13-row label matrix:
  - SUPPORTED is a local quote match, and its basis is recorded as `quote_in_shown_passage`;
  - INFERRED stays INFERRED even when a quote passes;
  - INSUFFICIENT keeps every reason;
  - CONFLICTED keeps both claims, both quotes and both results; a declared conflict that fails a check is UNCONFIRMED.
- `test_labels_do_not_touch_b2_knowledge_or_self`: the B2 flag is unchanged and no candidate is written.
- Confirmed again in the UI E2E (test 3).

**[this run], #26, grant binding and job safety.** The 22 named tests passed:
- the grant binds Workspace, purpose, source ids with content hashes, scope, provider, model, egress host, call, token and money budget, expiry and revocation;
- one call to the named provider and model, using `only_providers`;
- a crash while the request is out leaves it ambiguous, never resent;
- an exception from the call is ambiguous;
- cancel before the run, and cancel while the request is out;
- a revoked or expired grant stops the next call;
- budgets are checked before the call;
- changed sources or a changed egress host stop the call;
- recovery after a restart;
- idempotent proposal writes;
- Workspace isolation;
- grants are written only by the Owner route;
- the worker;
- the HTTP routes.

**[this run], #26, live on an isolated sandbox runtime** (:8797, scratch root):
- A wrong scope gets 409.
- A request for 99 calls and 999 h is capped at 3 calls and 24 h.
- The job succeeds.
- After revoke, a new job on that grant gets 409.
- A job left "sent, no answer" before a forced kill came back after restart as `PARTIAL / ambiguous` and was not resent by the worker.
- An Owner retry on the revoked grant waits with `grant_revoked` and sends nothing.

**Provider escape:** the library organize call and Library jobs cannot reach a provider other than the consented one. The chain is filtered with `only_providers`, and an answer naming another provider is thrown away. Both are tested.

## 6. Router issue #25 — open; decision needed

**[this run] Analysis** (posted on wade790720/sai#25):
- With `provider=X` and `allow_fallback=False`, two skips still reach another provider: X disabled, and X not configured or not eligible.
- Correction to the issue text: the quota skip is **not** an escape, because with fallback off the model chain is one model.

**Affected callers:**
- chat (`core.py`), research, and the Librarian, when a runtime is built with `allow_fallback=False`. The live runtime uses the default `True`.
- Not exposed: `self_document` (mock only), library organize and jobs (they use `only_providers`), and vision routes (they call the provider directly).

**Smallest safe correction, not implemented:** treat an explicit provider with fallback off as `only_providers={provider}`.

**Compatibility risk:** callers in that combination get "unavailable" instead of an answer from another provider.

**Negative tests:** draft wade790720/sai#27, `tests/test_router_provider_pinning_25.py`.
- Two strict xfails reproduce the escape (pinned `openai` reached `mock`).
- Two passing tests cover the quota case and the `only_providers` guard.

Not merged, no router change, issue not closed.

**Why the stack still merged:** #25 is router behaviour that already existed before this work. This stack neither introduces it nor depends on it, so it is not a blocker for this stack.

## 7. Remaining known findings

- **#25:** router pinning for other callers.
- **Bare `npx vitest run`:** collects Playwright specs (section 4).
- **Timing-sensitive 1 MB inline-spans test** (section 4).
- **Staged sources:** a staged (not activated) source cannot open its original file [earlier report].
- **Layout:** at 1024 px the source page covers the list [earlier report].
- **Not built:**
  - WS-A revision lineage and a PDF page map;
  - WS-F cross-language Library search;
  - essence as a job;
  - asynchronous import.
- **Evidence labels:** a sentence that merges figures from two sources shows INSUFFICIENT.
- **Job budgets:** token estimates are an upper bound; a money budget needs the Owner's price.

## 8. Working tree [this run]

The executor worktree (`.claude/worktrees/sai-intelligent-library-236b56`) was clean after every stage. It is now on `docs/library-integration-record`, which holds only this report, one LOG row and the CURRENT_STATE wording (a draft PR, not merged).

## 9. Local and remote sync [this run]

- **Remote:** `origin/main` = `baa7957`. Every merged PR head is on it.
- **Owner's checkout** (`C:\Users\Wade_TPE\Documents\Sai`): not touched; it is the Owner's working checkout and runtime source.
  - Local `main` is still `7be881a`, three PRs behind `origin/main`. Bring it up to date when the Owner chooses: `git pull --ff-only` there.
- **:8787:** not touched.
- **Executor branches:** `claude/sai-intelligent-library-236b56`, `feat/library-evidence-labels` and `feat/library-jobs` remain on origin, each equal to its merged head. Branch deletion was not part of the authorization.

## 10. Outstanding real-model acceptance

Not run: no paid or real provider was called at any stage, and every model call was a fake router or the sandbox MOCK. Outstanding for the Owner, after authorizing a provider, model and budget on a scratch copy:
- organize proposal quality;
- evidence-label rates on real essences;
- real job timing, errors and charges.

Also outstanding: V1-5-ACCEPTANCE-001, unchanged.
