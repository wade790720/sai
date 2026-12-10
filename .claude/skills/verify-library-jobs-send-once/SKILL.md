---
name: verify-library-jobs-send-once
description: "Formally checks that a Sai Library organise job never sends a model request again by itself after its outcome became unknown (crash, timeout, exception), that every call is charged to the grant, and that a grant is never overdrawn. Only an Owner retry or press may send again. Use when changing sai/knowledge/library_jobs.py (process, recover, retry, create, _name_regions, _run_batch, _charge) or walk_json in sai/models/provider_chain.py."
---

# verify-library-jobs-send-once

## Property (plain)

**Promise.** Once a request of an organise job (the region-naming request or a batch request) may have reached the provider and its outcome is unknown (a crash while it was out, an exception from the call, a timeout), Sai never sends that request again by itself. Another `process`, a restart and `recover` leave it ambiguous or failed. Only the Owner sends it again: `retry`, or a press of 送出並取得提議 that resumes the stopped job (`create`).

**Also checked.** Every HTTP call is charged to a grant before it goes out, and a grant's `used_calls` never passes `max_calls`.

**Harm if broken.** The Owner pays twice for one logical call, or a call runs that no grant paid for.

## Why this tool

The machine has no Java/TLC. The check is a finite-state breadth-first model checker in Python (stdlib only). Each modeled action is one append or one HTTP call in the code, named in brackets in the counterexample.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/knowledge/library_jobs.py`: `process`, `recover`, `retry`, `_resume`, `create` (resume of a stopped job), `_name_regions`, `_run_batch`, `_charge`; `walk_json` in `sai/models/provider_chain.py` (charge before each billable call, timeout ends the walk) |
| Last sync commit | `e21629ef` (library_jobs.py last changed in `3f06f5f7`) |
| Model | One job: a naming request, then one batch request, one grant with `max_calls=2`. Mark sent, charge and call are three steps, so a crash can fall between any two. One in-walk not_json retry per request. At most 2 Owner actions, each with the same grant or a new one. |
| Out of scope | More than one batch or job, cancel, quota model switches (unpaid by design, ADR-087), token and cost budgets, catalogue and content-hash checks, provider HTTP itself |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## When a change touches this

Run the check before claiming safe any change to how an organise job marks a request sent, charges the grant, calls the provider, recovers after a restart, or resumes on retry or press.

## Run

From the repo root:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py
```

Exit `0` and `PASS(faithful)` when every reachable state holds. Exit `1` and a counterexample path when not. About 2400 states, under a second.

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`, meaning the checker caught the break:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken auto-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken naming-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken send-before-charge
```

| Break | Expected catch |
|---|---|
| `auto-resend`: a PARTIAL job's ambiguous batch goes back to pending without the Owner | `SEND_ONCE_BROKEN batch` |
| `naming-resend`: process sends a naming request it finds already out | `SEND_ONCE_BROKEN naming` |
| `send-before-charge`: the call goes out before the grant row is written | `SEND_NOT_CHARGED` |

## Invariants (model)

- `SEND_ONCE_BROKEN`: a request's HTTP count rises while its last outcome is unknown. Only Owner actions clear unknown.
- `SEND_NOT_CHARGED`: HTTP calls across all requests exceed charges across all grants.
- `GRANT_OVERDRAWN`: the attached grant's used calls exceed `max_calls`.

## Reading a failure

Each step names the code in brackets. Replay it against `library_jobs.py`. If a step cannot happen in the code, the model is wrong: fix `model/check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the counterexample, the harm and the commit that introduced it. Never weaken an invariant to get a PASS.

## Honest limits

A PASS covers this model under the bounds above. It does not cover two batches whose crash and retry interleave, two jobs over the same sources, or concurrent `process` calls (the code runs one background loop; that is assumed, not checked).
