---
name: verify-library-jobs-send-once
description: "Formally checks that a Sai Library organise job never sends a model request again by itself after its outcome became unknown (crash, timeout, exception), that every call is charged to the grant, and that a grant is never overdrawn. Only an Owner retry or press may send again. A saved answer is written, never lost or sent for again. Use when changing sai/knowledge/library_jobs.py (process, recover, retry, create, _name_regions, _run_batch, _charge), job_answers.py (_write_answers, _write_owed, _write_batch) or walk_json in sai/models/provider_chain.py."
---

# verify-library-jobs-send-once

## Property (plain)

**Promise.** Once a request of an organise job (the region-naming request or a batch request) may have reached the provider and its outcome is unknown (a crash while it was out, an exception from the call, a timeout), Sai never sends that request again by itself. Another `process`, a restart and `recover` leave it ambiguous or failed. Only the Owner sends it again: `retry`, or a press of 送出並取得提議 that resumes the stopped job (`create`).

**Also checked.** Every HTTP call is charged to a grant before it goes out, and a grant's `used_calls` never passes `max_calls`. A stopped job whose batch was sent and has no result keeps that batch's `calls` above 0, so the preview's `resend_batches` names it before the Owner consents to a resume that sends it again. A job never ends while a saved answer, or a part of one, is not written, and a batch with a saved answer is not sent again, not after a press either. A stopped job that a person cancelled does nothing more. Such an answer is written with the service, consent and names it was asked with, and Sai writes it by itself also while the job waits for a person.

**Harm if broken.** The Owner pays twice for one logical call, or a call runs that no grant paid for.

## Why this tool

The machine has no Java/TLC. The check is a finite-state breadth-first model checker in Python (stdlib only). Each modeled action is one append or one HTTP call in the code, named in brackets in the counterexample.

## Coverage record

| Item | Value |
|------|--------|
| Code | `sai/knowledge/library_jobs.py`: `process`, `recover`, `retry`, `_resume`, `create` and `_go_on` (a press goes on with a job), `_name_regions`, `_run_batch`, `_set_aside`, `_usable_grant`, `_charge`, `cancel`, `_stop_if_cancelled`, `_wait`, `_lost` and `_save_answer`; `_end_broken_runs`, `stop` and `leave_to_the_person` in `sai/knowledge/job_loop.py`; `_write_answers`, `_write_owed`, `_with_saved_answers` and `_write_batch` in `sai/knowledge/job_answers.py`; `_Counted` in `sai/knowledge/job_requests.py`; `walk_json` in `sai/models/provider_chain.py` (asks to charge before each billable call, timeout ends the walk) |
| Last sync commit | The commit that added `tests/knowledge/test_sai796_two_windows.py` (`git log -1 --format=%h --diff-filter=A -- tests/knowledge/test_sai796_two_windows.py`), checked on top of `e49fcd5c`. In it `create` and `retry` share `_holds`, `retry` also refuses when a newer job covers its sources (the newer job's inputs and batches; a newer CANCELLED job only with the sources it sent), and the preview counts the charged batches without a result that a press resends (`resend_batches`). `_resume` keeps a batch's `calls`, so an earlier charge stays counted until the batch is sent again. SAI-738: `_Counted` writes the charge and then the mark as the request leaves, and takes both back when the last check finds a source taken away (`TakenAway`); a request that was not built or not written leaves its batch failed (`NotSent`), and a job that waits for an unreadable file or for a model goes back to PENDING (`WaitsForFile`, `WaitsForModel`). SAI-758: a press goes on with a job that waits for a model (`waits`), and the unreadable part of a batch goes to a second batch (`rest`) before the send (`SetAside`). A press whose consent names other sources asks for the region names again (`naming again`). SAI-785: an answer is saved (`ANSWERED`) and written in a later step, and the part whose file cannot be read goes to a later `answered` batch (`kept`) that waits. The answer, its state and what it was asked with (`asked`) are one row; a press gives a row from before that its own values first. A job that stopped for a person writes its saved answers (`_write_owed`) and stays stopped. An answer that cannot be written stays `answered` and the job waits (`WaitsForFile with a saved answer`). A row of an earlier version that is ambiguous although its answer is saved (`saved`) becomes `answered` at a retry or a press; one that is still sent becomes so at the start, which is the older answer followed by a crash. The row of an answer can be refused (`UNSAVED`): the answer stays in memory, and the job goes back in line once the row is saved (`_end_broken_runs`). A stop of the process before that loses it, as a stop before the answer does. A cancel (`cancel`) ends the run as CANCELLED at its next wait or answer, or when its request is lost, and a stopped job that carries one writes nothing by itself. SAI-759: `stop` in `sai/knowledge/job_loop.py` ends the run before its next request, and a reset or a restore of the personal files leaves a job in line, and a stopped one with a saved answer, to the person (`leave_to_the_person`, `reset`). SAI-786: the consent counts one naming call for each job a press goes on with, and a press takes the source asked longest ago first. The sends of one job did not change, and the model has no order of sources (`tests/knowledge/test_sai786_organise_consent.py` only). Several jobs under one grant are not in the model (`tests/knowledge/test_sai786_organise_consent.py` only). SAI-796: `create` and `retry` refuse a press whose consent is older than the last request of its sources (`_outdated`, `_asked_since`), before they change a row. A refusal changes no row, so the model has no step for it. `consent_rule_broken` asks in each state where a press is possible, for each choice of batches whose sources left the line: the consent of a new preview is accepted, and one from before a request does not send that batch again. This check covers one job that stopped or waits for a model. It does not cover a press while a job is in line or runs, nor a source that two jobs have. Random states with the real code, those cases included: `tests/knowledge/test_sai796_fresh_consent.py`. The refusal of SAI-609 is not a modeled step (the model has one job); the count is, as the batch's `counted` flag. |
| Model | One job: a naming request, then one batch request, then at most one more batch with the sources set aside from it, one grant with `max_calls=2`. Charge, mark sent and call are three steps, and taking the mark and the charge back are two more, so a crash can fall between any two. The answer with its state is one step, as it is one append. Its write and the write of its kept part are steps of their own, in a running job and in a stopped one. One in-walk not_json retry for the batch request (the naming request uses `walk`, which has none). At most 2 Owner actions, each with the same grant or a new one. The batch's `counted` flag stands for its `calls` field above 0: mark sent sets it, and only a request that stays here puts back what it was. |
| Out of scope | The provider and the list of sources of a consent: the model cannot see a title or a source that goes to a service without consent, nor a source left behind. How often a job that waits runs: a state that repeats counts as seen, so an endless run passes. New sources that a press adds to a waiting job. These are covered by `tests/knowledge/test_sai758_press_and_consent.py` only. A stop while a request is out: its answer is lost, and a retry can pay for it again. Two batches of the first plan, more than one job, a paid request that leaves just after a cancel, how often a failed write or a refused row is tried, and a disk that refuses a job row without a new answer (`_broken`; `test_sai785_paid_answer_waits.py` only), an earlier version's `write_failed` batch (tests only), a job that ends `internal_error` with a saved answer (tests only), quota model switches (unpaid by design, ADR-087), a batch failed because every model was refused before the call (no call, `calls` kept; tests only), token and cost budgets, catalogue and content-hash checks, provider HTTP itself |

Move the sync commit only after confirming the model still describes the code at the new commit (`/maintain-formal-verification-skill`).

## When a change touches this

Run the check before claiming safe any change to how an organise job marks a request sent, charges the grant, calls the provider, recovers after a restart, or resumes on retry or press.

## Run

From the repo root:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py
```

Exit `0` and `PASS(faithful)` when every reachable state holds. Exit `1` and a counterexample path when not. 1238775 states, one to two minutes.

Prove the checker can still fail (required after any edit to the model). Each must print `PASS(broken-...)` and exit `0`, meaning the checker caught the break:

```bash
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken auto-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken naming-resend
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken send-before-charge
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken overdraw
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken resume-forgets-charge
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken set-aside-after-send
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken press-takes-running-job
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken drop-unread-answer
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken resume-resends-answer
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken answer-before-state
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken press-changes-answer
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken only-a-person-writes
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken write-after-cancel
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken older-answer-resent
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken failed-write-drops-answer
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken refused-row-drops-answer
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken write-after-reset
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken refusal-asks-unfinished
python .claude/skills/verify-library-jobs-send-once/model/check.py --broken no-refusal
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
| `drop-unread-answer`: a saved answer is written without the source whose file cannot be read, and the job ends, as before SAI-785 | `PAID_ANSWER_LOST` |
| `resume-resends-answer`: a press puts a batch with a saved answer back in line to be sent | `PAID_ANSWER_RESENT` |
| `answer-before-state`: the answer and the state ANSWERED are two rows and Sai stops between them, as in the first version of SAI-785 | `PAID_ANSWER_RESENT` |
| `press-changes-answer`: a press changes the service and the names of a job, and the saved answer does not hold its own | `PAID_ANSWER_CHANGED` |
| `only-a-person-writes`: a job that waits for a person leaves its saved answer unwritten until a press | `PAID_ANSWER_STUCK` |
| `write-after-cancel`: a stopped job that a person cancelled writes its saved answer by itself | `WRITTEN_AFTER_CANCEL` |
| `older-answer-resent`: a retry sends an ambiguous batch of an earlier version although its answer is saved | `PAID_ANSWER_RESENT` |
| `failed-write-drops-answer`: a batch fails when its answer cannot be written, as before the second fix round of SAI-785 | `PAID_ANSWER_LOST` |
| `refused-row-drops-answer`: the run ends as failed when the row of the answer is refused, as before the third fix round of SAI-785 | `PAID_ANSWER_LOST` |
| `write-after-reset`: a stopped job writes its saved answer by itself after a reset or a restore | `WRITTEN_AFTER_RESET` |
| `refusal-asks-unfinished`: the check of a consent counts an unfinished batch whose sources left the line, as the first version of SAI-796 did | `FRESH_CONSENT_REFUSED` |
| `no-refusal`: a consent from before a request is accepted, as before SAI-796 | `OLDER_CONSENT_SENDS` |

## Invariants (model)

- `SEND_ONCE_BROKEN`: a request's HTTP count rises while its last outcome is unknown. Only Owner actions clear unknown.
- `SEND_NOT_CHARGED`: HTTP calls across all requests exceed charges across all grants.
- `GRANT_OVERDRAWN`: the attached grant's used calls exceed `max_calls`.
- `RESEND_NOT_ANNOUNCED`: the job is stopped (FAILED, PARTIAL, WAITING) or waits for a model, one of its batches was called and is not done, and the batch is not counted, so the next resume would send it again with no warning on the consent screen.
- `PAID_ANSWER_LOST`: the job ended (SUCCEEDED or FAILED) and a saved answer, or its kept part, is not written.
- `PAID_ANSWER_RESENT`: a request goes out again although its answer is saved.
- `PAID_ANSWER_CHANGED`: a saved answer is written with the service, consent and names of a later press.
- `PAID_ANSWER_STUCK`: a stopped job has a saved answer, or its kept part, and no step of Sai itself writes it. After a reset or a restore the answer waits for a person.
- `WRITTEN_AFTER_CANCEL`: a stopped job that a person cancelled goes on without a person.
- `WRITTEN_AFTER_RESET`: a job from before a reset or a restore goes on without a person.
- `FRESH_CONSENT_REFUSED`: a press with the number of a new preview is refused, when the job stopped or waits for a model. Each new preview says the same number, so no press would ever work.
- `OLDER_CONSENT_SENDS`: a press with a number from before a request sends that batch again.

## Reading a failure

Each step names the code in brackets. Replay it against `library_jobs.py`. If a step cannot happen in the code, the model is wrong: fix `model/check.py` and say what was wrong. If every step can happen, it is a bug in the product: report the counterexample, the harm and the commit that introduced it. Never weaken an invariant to get a PASS.

## Honest limits

A PASS covers this model under the bounds above. It does not cover two batches whose crash and retry interleave, two jobs over the same sources (the `sources_held` refusal in `retry` and the hold in `create` are covered by `tests/knowledge/test_library_jobs.py` only), the standing organise run of `auto_growth.py` (what marks its batches asked, and the batches `resend_batches` counts because another sender lost them, are covered by `tests/knowledge/test_sai736_paid_batch_once.py` and `test_sai229_chain_refusals.py` only), or concurrent `process` calls (the code runs one background loop; that is assumed, not checked).
