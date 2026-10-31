# JOB-RETRY-TIMEOUT-001 executor report

Callers: Owner / architect review only (markdown report). No runtime import.
API/schema: documents CognitionJob.not_before (optional ISO UTC) already in code.
User instruction: JOB-RETRY-TIMEOUT-001 — timeout does not switch model in same-job
retries; next round after cooldown; share approach with grant ticket; commit on branch;
測試指引：無 unless UI changes.

Branch: `fix/job-retry-timeout-001`  
Worktree: `C:\Users\Wade_TPE\Documents\Sai-worktrees\job-retry-timeout-001`  
Agent: Cursor (engineer)

## Did

- On TIMEOUT / NETWORK / PROVIDER_ERROR in a cognition growth or world phase, the job stays PENDING with `not_before` set to the shared next-round cooldown (`provider_chain.may_have_been_served` / `next_round_not_before`, same 15→120s transient wait as `route_health`).
- `CognitionWorker.process_job` before `not_before` is a no-op: no provider call, no attempt burn, so the same job never hops to the next model while the timed-out route is cooling.
- After cooldown, the worker scan retries the same batch on the same model (max 3 attempts unchanged).
- `provider_chain.switches` no longer treats a TIMEOUT-class cooldown as a chain hop; quota / rate-limit / invalid-model still walk the chain.
- Mock acceptance tests for growth and world routing; existing quota-walk coverage kept green.
- CURRENT_STATE `personal-world-cognition-pipeline` note updated.

## Did not

- No UI change; no SPEC version bump; no ROADMAP / handbook / validate_docs edits (protected).
- No real model calls; no writes to Owner `data/`; `:8787` untouched.
- Did not change ModelRouter cooldown durations.
- Did not wire activate-growth HTTP batch “next round” beyond sharing the helper APIs (grant ticket already stops the walk on timeout).

## Needs a decision

- None for merge of this ticket. ADR-087 remains proposed; this ticket implements the architect handover note without amending the ADR text.

## Verification

| Check | Result | Source |
|-------|--------|--------|
| `pytest tests/test_job_retry_timeout_001.py` + bind/grant related | 66 passed | executor |
| `pytest tests/test_world_001e2.py` | 19 passed | executor |
| `pytest -q -m quick` | 483 passed, 1 skipped, 2 failed (`test_test_isolation_002` env/net-use — unrelated to this diff) | executor |
| `python scripts/validate_docs.py` | PASS | executor |
| `npx vitest run --dir src` (ui) | 258 passed (45 files) | executor |
| `npx vite build` (ui) | PASS | executor |
| Full `pytest -q -n 4 --dist loadgroup` | for independent verifier | — |

## 測試指引：無

No visible UI change.
