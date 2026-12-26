---
name: verify-library-jobs-send-once
description: "Formally checks that a Sai Library organise job never sends a model request again by itself after its outcome became unknown (crash, timeout, exception), that every call is charged to the grant, and that a grant is never overdrawn. Only an Owner retry or press may send again. Use when changing sai/knowledge/library_jobs.py (process, recover, retry, create, _name_regions, _run_batch, _charge) or walk_json in sai/models/provider_chain.py."
---

# verify-library-jobs-send-once

## Property (plain)

**Promise.** Once a request of an organise job (the region-naming request or a batch request) may have reached the provider and its outcome is unknown (a crash while it was out, an exception from the call, a timeout), Sai never sends that request again by itself. Another `process`, a restart and `recover` leave it ambiguous or failed. Only the Owner sends it again: `retry`, or a press of 送出並取得提議 that resumes the stopped job (`create`).

**Also checked.** Every HTTP call is charged to a grant before it goes out, and a grant's `used_calls` never passes `max_calls`. A stopped job whose batch was sent and has no result keeps that batch's `calls` above 0, so the preview's `resend_batches` names it before the Owner consents to a resume that sends it again.

**Harm if broken.** The Owner pays twice for one logical call, or a call runs that no grant paid for.

## Why this tool

The machine has no Java/TLC. The check is a finite-state breadth-first model checker in Python (stdlib only). Each modeled action is one append or one HTTP call in the code, named in brackets in the counterexample.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/knowledge/library_jobs.py`: `process`, `recover`, `retry`, `_resume`, `create` and `_go_on` (a press goes on with a job), `_name_regions`, `_run_batch`, `_set_aside`, `_usable_grant`, `_charge`; `_Counted` in `sai/knowledge/job_requests.py`; `walk_json` in `sai/models/provider_chain.py` (asks to charge before each billable call, timeout ends the walk) |
| Last sync commit | The commit that added the `sources_held` refusal to `retry` (`git log -1 --format=%h -S"sources_held" -- sai/knowledge/library_jobs.py`), checked on top of `809889a7`. In it `create` and `retry` share `_holds`, `retry` also refuses when a newer job covers its sources (the newer job's inputs and batches; a newer CANCELLED job only with the sources it sent), and the preview counts the charged batches without a result that a press resends (`resend_batches`). `_resume` keeps a batch's `calls`, so an earlier charge stays counted until the batch is sent again. SAI-738: `_Counted` writes the charge and then the mark as the request leaves, and takes both back when the last check finds a source taken away (`TakenAway`); a request that was not built or not written leaves its batch failed (`NotSent`), and a job that waits for an unreadable file or for a model goes back to PENDING (`WaitsForFile`, `WaitsForModel`). SAI-758: a press goes on with a job that waits for a model (`waits`), and the unreadable part of a batch goes to a second batch (`rest`) before the send (`SetAside`). A press whose consent names other sources asks for the region names again (`naming again`). The refusal is not a modeled step (the model has one job); the count is, as the batch's `counted` flag. |
| Model | One job: a naming request, then one batch request, then at most one more batch with the sources set aside from it, one grant with `max_calls=2`. Charge, mark sent and call are three steps, and taking the mark and the charge back are two more, so a crash can fall between any two. One in-walk not_json retry for the batch request (the naming request uses `walk`, which has none). At most 2 Owner actions, each with the same grant or a new one. The batch's `counted` flag stands for its `calls` field above 0: mark sent sets it, and only a request that stays here puts back what it was. |
| Out of scope | The provider and the list of sources of a consent: the model cannot see a title or a source that goes to a service without consent, nor a source left behind. How often a job that waits runs: a state that repeats counts as seen, so an endless run passes. New sources that a press adds to a waiting job. These are covered by `tests/knowledge/test_sai758_press_and_consent.py` only. Two batches of the first plan, more than one job, cancel, quota model switches (unpaid by design, ADR-087), a batch failed because every model was refused before the call (no call, `calls` kept; tests only), token and cost budgets, catalogue and content-hash checks, provider HTTP itself |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## When a change touches this

Run the check before claiming safe any change to how an organise job marks a request sent, charges the grant, calls the provider, recovers after a restart, or resumes on retry or press.

## Run

From the repo root:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py
```

Exit `0` and `PASS(faithful)` when every reachable state holds. Exit `1` and a counterexample path when not. 217869 states, about four seconds.

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`, meaning the checker caught the break:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken auto-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken naming-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken send-before-charge
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken overdraw
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken resume-forgets-charge
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken set-aside-after-send
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken press-takes-running-job
```

| Break | Expected catch |
|---|---|
| `auto-resend`: a PARTIAL job's ambiguous batch goes back to pending without the Owner | `SEND_ONCE_BROKEN batch` |
| `naming-resend`: process sends a naming request it finds already out | `SEND_ONCE_BROKEN naming` |
| `send-before-charge`: the call goes out before the grant row is written | `SEND_NOT_CHARGED` |
| `overdraw`: a batch is sent although the attached grant has no call left, as a resumed job with more batches than its new grant has calls would | `GRANT_OVERDRAWN` |
| `resume-forgets-charge`: the Owner's resume sets the batch's `calls` to 0, as `_resume` did before SAI-609 fix round 2, and the resumed job stops before it sends the batch | `RESEND_NOT_ANNOUNCED` |
| `set-aside-after-send`: a source that was in a request that left goes to the later batch, which sends it again | `SEND_ONCE_BROKEN rest` |
| `press-takes-running-job`: a press goes on with a job whose request is still out, not only with one that waits for a model | `SEND_ONCE_BROKEN batch` |

## Invariants (model)

- `SEND_ONCE_BROKEN`: a request's HTTP count rises while its last outcome is unknown. Only Owner actions clear unknown.
- `SEND_NOT_CHARGED`: HTTP calls across all requests exceed charges across all grants.
- `GRANT_OVERDRAWN`: the attached grant's used calls exceed `max_calls`.
- `RESEND_NOT_ANNOUNCED`: the job is stopped (FAILED, PARTIAL, WAITING) or waits for a model, one of its batches was called and is not done, and the batch is not counted, so the next resume would send it again with no warning on the consent screen.

## Reading a failure

Each step names the code in brackets. Replay it against `library_jobs.py`. If a step cannot happen in the code, the model is wrong: fix `model/check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the counterexample, the harm and the commit that introduced it. Never weaken an invariant to get a PASS.

## Honest limits

A PASS covers this model under the bounds above. It does not cover two batches whose crash and retry interleave, two jobs over the same sources (the `sources_held` refusal in `retry` and the hold in `create` are covered by `tests/knowledge/test_library_jobs.py` only), the standing organise run of `auto_growth.py` (what marks its batches asked, and the batches `resend_batches` counts because another sender lost them, are covered by `tests/knowledge/test_sai736_paid_batch_once.py` and `test_sai229_chain_refusals.py` only), or concurrent `process` calls (the code runs one background loop; that is assumed, not checked).
