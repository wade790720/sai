---
name: verify-library-jobs-send-once
description: "Formally checks that a Sai LibraryJobs provider request marked SENT is never auto-resent after crash/recover or re-process — only an Owner retry may reset and send again. Use when changing library_jobs.py process/recover/retry, grant charging, or ambiguous-call handling."
---

# verify-library-jobs-send-once

## Property (plain)

**Promise:** After a Library reorg job records that a provider request was `sent`, Sai must not send that job's request again by itself. A restart or another `process` leaves the call `ambiguous` / job `partial`. Only an **Owner retry** may clear the call back to `not_sent` and allow one new send (which spends another grant call).

**Harm if broken:** The Owner can be charged twice for one logical call, or a duplicate model request runs after an ambiguous outcome.

## Why this tool

This machine has no Java/mise TLC install. The check is a **finite-state BFS model checker in Python** (stdlib only) that mirrors the control decisions in `sai/knowledge/library_jobs.py` (`process`, `recover`, `retry`). Ordering/ambiguity suits a model checker; Python matches the repo and stays one-command. Prefer `/statechart` + TLA+ later if you install Java — do not copy TLC CLI flags here.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/knowledge/library_jobs.py` — `LibraryJobs.process`, `LibraryJobs.recover`, `LibraryJobs.retry` (provider_call status transitions `not_sent` / `sent` / `answered` / `ambiguous`) |
| Last sync commit | `8d1951e` |
| Bounds | One job, one grant with `max_calls=2`, at most 2 Owner retries, crash may fire once per running-sent state; no multi-job concurrency, no chain walk internals |
| Out of scope | Actual HTTP to providers, JSON parse retries inside `walk_json`, catalogue/source-hash waits, cancel mid-flight answer discard, money/token budget math |

Move **Last sync commit** forward only after you confirm the model still describes those functions at the new commit (`/maintain-formal-verification-skill`).

## When a change touches this

If a diff edits `library_jobs.py` send/recover/retry paths, or grant `used_calls` charging around SENT, run the check before claiming the change is safe.

## Run

From the repo root:

```bash
python .cursor/skills/verify-library-jobs-send-once/model/check.py
```

Exit `0` and print `PASS` when every reachable state obeys the invariant. Exit `1` and print a counterexample path in code words when not.

Prove the checker can fail (required once after edits to the model):

```bash
python .cursor/skills/verify-library-jobs-send-once/model/check.py --broken-auto-resend
```

Expect `PASS(broken-auto-resend)` and exit `0` — that means the checker **caught** the illegal resend. If it prints `PASS(faithful)`-style success without catching a break, the checker itself is wrong. Do not use `--broken-auto-resend` as the everyday default; everyday is the faithful model.

## Invariant (model)

`send_count` may increase only on a transition from `call=not_sent` through the modeled `MarkSentAndCharge` action. From `call=sent` or `call=ambiguous`, `ProcessAgain` and `Recover` must not increase `send_count`. `OwnerRetry` may set `call=not_sent` again when the job is retryable.

## Reading a failure

The checker prints numbered steps like: start → mark sent → crash recover → process again (illegal send). Map those names to `process` / `recover` / `retry` in `library_jobs.py`. A real bug in product code is a finding — do not weaken the invariant to make PASS. A modeling error is fixed in `model/check.py`, then re-sync.

## Honest limits

A PASS covers the **model under the bounds above**, not the whole Sai runtime, not concurrent jobs, and not the provider HTTP client.
