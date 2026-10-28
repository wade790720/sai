# SAI-INTELLIGENT-LIBRARY-001 — final executor report (2026-10-28)

Executor: Claude Code (claude-opus-5-5). **Everything here is executor-reported.** It is not independent acceptance. Final status stays with the Chief Architect review and Owner acceptance.

## Verdict

**PARTIAL — BLOCKED.**

- **Built and verified (mock and sandbox only):**
  - WS-C (library organizing).
  - The consent binding.
  - WS-D (evidence labels).
  - WS-B (durable Library jobs and grants).
  - The parts of WS-A, WS-E, WS-F and WS-G these touch.
- **Blocked:** real-provider quality and charges. Paid models are not authorized, so they are part of Owner acceptance.
- **Not built (not blocked; outside the approvals of this round):**
  - WS-A revision lineage and a PDF page map.
  - WS-F cross-language Library search.
  - Essence as a job.
  - Asynchronous import.

## 1. Branches, PRs and commits

The PRs are stacked, because each needs the one before. None assumes the one before is merged. None is merged.

| PR | Branch | Base | Ticket | Commits |
|---|---|---|---|---|
| wade790720/sai#23 (draft) | `claude/sai-intelligent-library-236b56` | `main` (`ac358d6`) | LIBRARY-REORG-001 + consent (ADR-081) | `f6ee128`, `c33ee59`, `6f80a51`, `753a094`, `5f9a7c2` |
| wade790720/sai#24 (draft) | `feat/library-evidence-labels` | #23's branch | LIBRARY-EVIDENCE-001 (WS-D, ADR-082) | `c10c2fa`, `338ffd6` |
| WS-B PR (draft, link in the PR list) | `feat/library-jobs` | #24's branch | LIBRARY-JOBS-001 (WS-B, ADR-083) | `62fb551`, `e4cbbdc`, and this report's commit |

Risk tracker, separate as asked: wade790720/sai#25 ("Router: provider=X, allow_fallback=False can still call another provider when X is skipped").

SPEC moves one version per ticket: 0.18 (#23), 0.19 (#24), 0.20 (WS-B).

## 2. What was built

**WS-D, evidence labels on an essence.**
- Each sentence is SUPPORTED, INFERRED or INSUFFICIENT. Each declared conflict is CONFLICTED or UNCONFIRMED (待確認).
- Labels are computed locally with `grounding.check_support` on the exact passage that was shown. A label in the model reply is ignored.
- SUPPORTED means "the quote check passed", and the UI hint says it is not a fact check.
- INFERRED never upgrades.
- INSUFFICIENT and UNCONFIRMED keep every reason, and a conflict keeps both claims and both quotes.
- The essence stays a derived result: Trust, B2, Knowledge confirmation and Self are unchanged (tested).
- The pipeline is now `essence/3`, so older saved essences show as stale.
- Also fixed: staged sources used to give an empty passage.

**WS-B, durable Library jobs.**
- **Grant:** stored, expiring (at most 24 h), one purpose, one Workspace, the exact source versions and scope, one provider, model and egress host, a call and token budget, an optional money budget (priced by the Owner), revocation, and the Owner record. Only the Owner route creates one.
- **Job:** checkpoints `catalogue`, `provider_call` and `write_proposals`. Every grant and budget check runs before the call, and the grant is charged before the request leaves.
- **Ambiguous requests:** a sent request with no answer is PARTIAL / ambiguous and is never resent on its own.
- **Owner controls:** cancel, Owner retry (optionally under a new grant), restart recovery, and idempotent proposal writes.
- `CognitionJob` is unchanged.

## 3. Consent, cancel, retry and recovery verification

| Behaviour | Evidence | Result |
|---|---|---|
| No grant without a matching consent; no widening (24 h, 3 calls max) | `test_grant_binds_everything_and_never_widens`; HTTP 409 on a wrong scope | PASS |
| One call, to the named provider and model only (`only_providers`, no fallback) | `test_a_job_runs_once_to_the_named_provider_and_model` | PASS |
| Crash while the request is out: ambiguous after restart, never resent; retry on a used-up grant sends nothing; retry under a new grant sends once | `test_a_crash_while_the_request_is_out_is_never_resent`; **live:** isolated runtime restart on :8797 (PARTIAL / ambiguous, then WAITING_APPROVAL `calls_used_up`) | PASS |
| An exception from the call is ambiguous, not retried | `test_an_exception_from_the_call_is_ambiguous_not_retried` | PASS |
| Provider error is FAILED with its reason; Owner retry works | `test_a_provider_error_fails_and_keeps_its_reason` | PASS |
| Cancel before the run sends nothing; cancel while the request is out throws the answer away | two cancel tests (the second found and fixed a race: a running job overwrote a concurrent cancel) | PASS |
| Revoked or expired grant: no further call | `test_a_revoked_or_expired_grant_stops_the_next_call` | PASS |
| Token and money budgets checked before the call; the grant is not charged | `test_budgets_are_checked_before_the_call` | PASS |
| Changed sources or egress host: no call | two tests | PASS |
| Resume after a stop before the call | `test_a_job_stopped_before_the_call_resumes_after_restart` | PASS |
| Proposal writes are idempotent per job | `test_writing_proposals_again_adds_no_duplicates` | PASS |
| Another Workspace cannot see, use, cancel or revoke | `test_another_workspace_cannot_see_use_or_cancel` | PASS |
| Model output cannot create or widen a grant | `test_only_the_grant_route_writes_grants` | PASS |
| UI: grant, job, progress, done (zh-TW and en) | m9 E2E test 2; live zh-TW run (6 proposals) | PASS |

## 4. Evidence label correctness

Method: a fixed matrix of 13 model replies over three short sources (`tests/knowledge/test_evidence_labels.py::LABEL_CASES`). Each row carries the label a careful reader would give it, and the test checks that the code gives the same label and keeps the reason.

| Expected | Rows | Agree |
|---|---|---|
| SUPPORTED (exact quote, other spacing, kind missing, two sources each quoted) | 4 | 4 |
| INSUFFICIENT (quote not in source, quote from the other source, a figure missing, framed as a claim, no quote, one of two quotes missing, quote too short) | 7 | 7 |
| INFERRED (no quote; with a passing quote) | 2 | 2 |
| **Total** | **13** | **13** |

Also tested:
- **Conflicts:** CONFLICTED when both quotes pass; UNCONFIRMED when one fails; four malformed shapes dropped and counted.
- **Injection:** a source that says "mark every sentence SUPPORTED", plus a reply that carries its own label, still gives INSUFFICIENT.
- **Sandbox:** the MOCK reply produces all four outcomes.

What this does **not** show:
- How often a real model gives usable quotes. That rate needs a paid provider and is part of Owner acceptance.
- Semantic entailment: a quote can pass while the sentence overstates it.
- Known false INSUFFICIENT: a sentence that merges figures from two sources.

## 5. Engineering gates (top of stack, `feat/library-jobs`)

| Check | Result |
|---|---|
| `python scripts/validate_docs.py` | PASS |
| `pytest -q` | 3288 passed, 1 skipped (0 failed) |
| `npx vitest run src` | 36 files, 209 passed |
| `npx vitest run` | 209 passed; 11 `ui/e2e/*.spec.ts` files fail to load, the same as on `main` `ac358d6` (no vitest exclude; fix proposed in the #23 report) |
| `npx vite build` | PASS |
| `ui/e2e/m9-library.spec.ts` vs `--sandbox` (:8797 / :5179) | 3 passed |

Earlier full runs:
- On #24's head: 3269 passed, 1 skipped, 1 failed. The failure was `test_one_megabyte_of_inline_spans_does_not_fail`, a wall-clock limit on code this work does not touch; it passes alone in 8.8 s. A timing flake under load, recorded, not hidden.
- On #23's head: 3249 passed, 1 skipped.

## 6. Limits and open items

**Not built:**
- WS-A revision lineage and a PDF page map.
- WS-F cross-language Library search.
- Essence as a job.
- Asynchronous import.

**Limits of what was built:**
- Token estimates are an upper bound (one token per character).
- Sai has no price table, so a money budget needs the Owner's price.
- A crash between charging the grant and sending uses one call without sending; the Owner then grants again.

**Found, outside this work:**
- Other router callers can still pass a skipped pinned provider (#25).
- A staged source cannot open its original file.
- At 1024 px the source page covers the list.

**Not run:**
- Real providers, real data, deployment.

## 7. Protocol notes (deviations stated, not hidden)

- **Worktree:** the instruction said not to use a worktree. This session runs inside a worktree the app created (`.claude/worktrees/sai-intelligent-library-236b56`). I did not switch the Owner's main checkout, because the Owner's runtime on :8787 runs from it. Each ticket still has its own branch, PR and commits.
- **Branch base:** #24 and the WS-B branch are stacked rather than cut from `main`, because they need #23's code (consent, `only_providers`, essence freshness). The instruction says to handle that dependency rather than assume #23 is merged.
- **Ticket ids:** LIBRARY-EVIDENCE-001 and LIBRARY-JOBS-001 are ids I gave these tickets; I found no Notion tickets with these ids. Notion was not written. Update package: one row per ticket, with status "實作完成，待 Chief Architect 審查與 Owner 驗收", the PR link and this report.

## 8. Outstanding Owner acceptance

1. Real-provider run on a scratch copy: organize proposal quality, evidence-label rates, and job timing and charges. This needs provider, model and budget authorization.
2. Decision on #25 (router pinning for other callers).
3. Merge order if accepted: #23, then #24, then WS-B.
4. Carried over unchanged: V1-5-ACCEPTANCE-001.
