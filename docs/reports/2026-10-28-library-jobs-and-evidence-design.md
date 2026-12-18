# WS-B and WS-D: minimal compatible design (proposal, 2026-10-28)

Status: **proposal only.** Nothing here is built. The Chief Architect approved the direction on 2026-10-28. Building either part waits for approval of this design.

Both parts reuse what exists. Neither changes `CognitionJob`, the global Trust or B2 policy, the Self, or the permission model.

---

## WS-B, LIBRARY-JOBS-001: durable Library jobs

### Problem

Today the organize call and the essence call are synchronous HTTP requests. If the process stops halfway, nothing records what happened. In particular, nothing records whether a provider was already called. There is no cancel and no retry policy.

### Reuse

- **Pattern.** `sai/runtime/cognition_job.py` and `cognition_worker.py`. That means an append-only JSONL store where the latest row per id wins, and a phase is checkpointed on the job before the next phase starts. A recovery pass on start resumes from the last checkpoint.
- **Code.** None shared. `CognitionJob` keeps its contract. The new store is a sibling with the same discipline: `sai/runtime/library_job.py`, file `<workspace>/knowledge/library/jobs.jsonl`.
- **Consent.** The ADR-081 consent shape `{purpose, provider, scope}`.

### Job record

| Field | Meaning |
|---|---|
| `id`, `workspace_id` | The job, and the one Workspace it may touch. Another Workspace's id is not found. |
| `kind` | `reorganize` first. `essence` second. Import inventory later, only if the Owner decides import becomes asynchronous. |
| `inputs` | Source ids, each with its `content_hash`, and the `scope` hash. |
| `pipeline_version` | For example `library-reorg/1`. |
| `state` | PENDING, RUNNING, WAITING_APPROVAL, SUCCEEDED, PARTIAL, FAILED, CANCELLED. |
| `phases[]` | `{name, status, attempts, checkpoint, error_class, error}`. Example for reorganize: `catalogue`, `provider_call`, `write_proposals`. |
| `grant` | The authorization this job runs under (see below). None → WAITING_APPROVAL. |
| `provider_call` | `{request_id, status: not_sent | sent | answered | ambiguous, provider, model}`. |
| `cancel_requested_at` | Set by the Owner. |
| `cost` | Estimated tokens before the call; the reported usage after it, when the provider gives one. |

### Grant: the one new contract that needs a decision

A job may run after the Owner leaves the screen, so per-request consent is not enough. The proposal is a stored `LibraryJobGrant`:

`{purpose, scope, provider, max_calls, max_tokens, expires_at, revoked_at, granted_by: owner}`

- A grant covers one purpose, one source set (scope hash) and one provider. It is never global.
- It expires (default: 24 hours) and the Owner can revoke it. A revoked or expired grant stops the job before its next provider call.
- Budget: `max_calls` (default 1) and `max_tokens`. A job that would exceed them waits as WAITING_APPROVAL.
- The grant is a file row the Owner wrote through a route. Imported text and model output can never create or widen one.

**Decision needed.** Approve a stored, expiring grant. Without it, jobs can still checkpoint and recover, but every provider call must be confirmed live.

### Rules

- **Idempotent writes.** Every proposal row carries `job_id`. A rerun of `write_proposals` first reads rows that already have this `job_id` and writes only the missing ones.
- **Provider calls are never exactly-once.** Before sending, the job writes `provider_call.status = sent` with a `request_id`. After a restart, a `sent` call with no answer becomes `ambiguous`, and the job becomes PARTIAL. It is **not** retried automatically. The Owner sees "this request may have been charged" and can retry by hand; a retry uses one more `max_calls`.
- **Bounded retries.** Local phases retry up to 3 times with backoff. Provider errors that mean "do not retry" (the router's `NO_FALLBACK_ERRORS`) fail the phase at once.
- **Cancel.** Cancellation is checked before each phase and right before the provider call. A call already sent cannot be recalled; if cancel arrives before the answer, the answer is thrown away and the job is CANCELLED.
- **One provider only.** The call uses `only_providers={grant.provider}` (added in this branch).
- **Recovery.** On start, RUNNING jobs older than a timeout resume from their last checkpoint, the same way the cognition worker does.
- **Worker.** One supervised thread, a separate instance from the cognition worker. Tests never start it; they call `process_one(job_id)` directly.

### UI

In the existing organize panel: a progress line per job (phase name, plain words), Cancel, Retry (only for FAILED or ambiguous), and the reason when a job waits for approval. No new screen.

### Tests (mock provider, temporary root)

A crash after `provider_call=sent` leaves the call ambiguous and sends no second call. A cancel before the call sends no call. An expired or revoked grant sends no call. A rerun of `write_proposals` writes no duplicate rows. Restart recovers from each phase. Another Workspace cannot see or cancel the job. `max_calls` is enforced.

### Not in scope

Asynchronous import (a separate Owner decision), a queue across processes, SQLite, scheduled runs.

---

## WS-D: evidence labels on derived summaries

### Problem

An essence sentence cites a source id. A valid id does not show that the source supports the sentence.

### Scope

Essence output only. That is a derived artifact (WS-E) and never becomes Knowledge, Claim, Evidence or Self. Knowledge candidates, `growth.require_quote_for_activated_source` (B2) and KNOWLEDGE-TRUST-002 do not change.

### Change

1. The essence prompt asks each logic sentence for `support: [{source_id, quote}]` and `kind: stated | inferred`. It also asks for an optional `conflicts: [{source_ids: [a, b], about}]`.
2. **Local check, reusing `sai/cognition/grounding.check_support`.** The materials are the exact passages that were shown in the catalogue. Same rules as growth: the quote must be in the named passage, must not be framed as a claim, myth or question, and every number in the sentence must be in the quote.
3. Labels per sentence:

| Label | When |
|---|---|
| SUPPORTED | Every cited source has a quote that passes the check. |
| INFERRED | The model marks it `inferred`, or gives no quote. Shown as Sai's interpretation; not dropped. |
| CONFLICTED | A declared conflict whose two sides each pass the check on their own source. A declared conflict without passing quotes is not shown as one. |
| INSUFFICIENT | A quote was given but fails the check. The reason is kept, for example "the quote is not in this source". |

4. Saved rows (`essence.jsonl`) keep the label, the quote and the reason. `essence.PIPELINE_VERSION` moves to `essence/3`. Results saved before that show as stale (`pipeline_changed`), because of the WS-E rule built in this branch.
5. UI: a small label on each sentence. Expanding it shows the quote and the source. INFERRED and INSUFFICIENT look different from SUPPORTED. The Owner can still open every source.
6. Measurement: `scripts/eval_essence.py` counts labels with the mock provider. Real-model numbers belong to Owner acceptance, together with the quote-ratio measurement of V1-5-ACCEPTANCE-001.

### Tests

A quote that is not in the passage, a missing number and a framed quote each give INSUFFICIENT. `kind: inferred` gives INFERRED. A conflict with both quotes valid gives CONFLICTED, and with one invalid quote it is not conflicted. Text inside a source that tells the model to label everything SUPPORTED has no effect, because the label is computed locally. The B2 flag value is unchanged after a run.

### Decision needed

Agree on the four definitions above, especially CONFLICTED (declared by the model, confirmed by two passing quotes).

---

## Order

1. WS-D first. It is local, reuses `check_support`, and needs no stored authorization.
2. WS-B second: the store, worker and grant, with `reorganize` as the first job kind.

Each part is one ticket on its own branch, with the four checks, a LOG entry and an executor report.
