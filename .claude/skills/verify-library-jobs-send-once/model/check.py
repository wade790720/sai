#!/usr/bin/env python3
"""BFS model of LibraryJobs send-once (LIBRARY-JOBS-001), as of the sync commit in SKILL.md.

One organise job with a region-naming request, one batch request, and a second batch for the part of the first whose
file could not be read (`rest`), all under one grant.
Each action below is one append (or one HTTP call) in sai/knowledge/library_jobs.py or job_answers.py; the
name in brackets is the code that does it.
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace

PENDING, RUNNING, PARTIAL, FAILED, WAITING, SUCCEEDED, CANCELLED = (
    "PENDING",
    "RUNNING",
    "PARTIAL",
    "FAILED",
    "WAITING",
    "SUCCEEDED",
    "CANCELLED",
)
# A request's progress. CHARGED = the grant row is written and the job row still says "pending", MARKED = the "sent" row
# is written too, FLIGHT = the HTTP call is out ("sent" as well), UNMARKED = the "sent" row is taken back and the charge
# is not yet.
REQ_PENDING, CHARGED, MARKED, FLIGHT, UNMARKED = "pending", "charged", "marked", "flight", "unmarked"
# ANSWERED = the answer is saved and not written yet.
ANSWERED, DONE, REQ_FAILED, AMBIGUOUS = "answered", "done", "failed", "ambiguous"
# The answer came and its row was refused: only the memory has it, and the stored row says "sent".
UNSAVED = "unsaved"
SENT_LIKE = (MARKED, FLIGHT)
NOT_OUT = (REQ_PENDING, CHARGED, UNMARKED)  # what a restart finds as "pending"

MAX_CALLS = 2
OWNER_ACTIONS = 2  # Owner retries or presses (each may bring a new grant)
STORED, OLDER, CHANGED = "stored", "older", "changed"
ABSENT = "absent"  # no source of the batch was set aside, so there is no second batch
NOT_JSON_RETRIES = 1  # in-walk retry after a reply that is not JSON (walk_json)


@dataclass(frozen=True)
class Req:
    status: str = REQ_PENDING
    http: int = 0
    unknown: bool = False  # the last call's outcome is unknown (it may have been charged)
    retries: int = NOT_JSON_RETRIES
    counted: bool = False  # the batch's calls field is above 0, so resend_batches counts it
    counted_before: bool = False  # the same before the mark, which a request that stays here puts back
    lost: bool = False  # only in a broken run: a saved answer was thrown away
    saved: bool = False  # ambiguous in a row of an older version, although its answer is saved
    kept: bool = False  # a part of the answer is in a later `answered` batch, because a file cannot be read
    # What the saved answer was asked with (service, consent, names): stored in its row, in an OLDER row only on the
    # job, or CHANGED by a press before it was stored.
    asked: str = STORED


@dataclass(frozen=True)
class State:
    job: str = PENDING
    naming: Req = Req()
    batch: Req = Req()
    rest: Req = Req(status=ABSENT)
    waits: bool = False  # PENDING because no model can answer: a press goes on with this job
    reset: bool = False  # stopped by a reset or a restore: nothing of this job is written before a person acts
    cancel: bool = False  # cancel_requested_at: a person cancelled, and the run has not ended as CANCELLED
    used: int = 0  # used_calls of the grant attached now
    charged: int = 0  # charges across every grant
    owner_left: int = OWNER_ACTIONS


#: Nothing follows a cancelled job, so all of them are one state.
THE_CANCELLED = State(job=CANCELLED)


def http_total(s: State) -> int:
    return s.naming.http + s.batch.http + s.rest.http


def invariant(s: State) -> str | None:
    if s.used > MAX_CALLS:
        return f"GRANT_OVERDRAWN used={s.used} max={MAX_CALLS}"
    if http_total(s) > s.charged:
        return f"SEND_NOT_CHARGED http={http_total(s)} charged={s.charged}"
    for name in ("batch", "rest"):
        b = getattr(s, name)
        stopped = s.job in (FAILED, PARTIAL, WAITING) or s.waits
        if stopped and b.status not in (DONE, ANSWERED) and b.http and not b.counted:
            return f"RESEND_NOT_ANNOUNCED {name} {b.status} http={b.http}: a resume sends it again unannounced"
        if s.job in (SUCCEEDED, FAILED) and (b.status == ANSWERED or b.kept or b.lost):
            return f"PAID_ANSWER_LOST {name}: the job ended and a saved answer is not written"
    return None


def owes(r: Req) -> bool:
    return r.status == ANSWERED or r.kept


def send_once_broken(prev: State, nxt: State) -> str | None:
    if nxt.job == CANCELLED:
        return None
    if prev.cancel and prev.job != RUNNING and nxt.owner_left == prev.owner_left:
        return "WRITTEN_AFTER_CANCEL: a stopped job that a person cancelled goes on without a person"
    if prev.reset and nxt.owner_left == prev.owner_left:
        return "WRITTEN_AFTER_RESET: a job from before a reset goes on without a person"
    for name in ("naming", "batch", "rest"):
        a, b = getattr(prev, name), getattr(nxt, name)
        if b.http > a.http and a.unknown:
            return f"SEND_ONCE_BROKEN {name}: resent after an unknown outcome without the Owner"
        if b.http > a.http and (a.status in (ANSWERED, UNSAVED) or a.kept or a.lost):
            return f"PAID_ANSWER_RESENT {name}: sent again although its answer is saved"
        if a.asked == CHANGED and owes(a) and (a.status, a.kept) != (b.status, b.kept):
            return f"PAID_ANSWER_CHANGED {name}: written with the service and names of a later press"
    return None


def stuck(s: State, nexts: list[tuple[str, State]]) -> str | None:
    """A stopped job that has a saved answer needs a step of Sai itself that writes it."""
    if s.job not in (PARTIAL, FAILED, WAITING) or s.reset or s.cancel:
        return None
    for name in ("batch", "rest"):
        r = getattr(s, name)
        if owes(r) and not any(n.owner_left == s.owner_left and not owes(getattr(n, name)) for _, n in nexts):
            return f"PAID_ANSWER_STUCK {name}: only a person can have the saved answer written"
    return None


def consent_rule_broken(s: State, *, broken: str | None) -> str | None:
    """What a press is told in this state, for each choice of batches whose sources the person placed or turned off
    (`gone`). A refusal changes no row, so it is checked here and is no step [_outdated, _to_send]."""
    if s.job not in (FAILED, PARTIAL, WAITING) and not (s.job == PENDING and s.waits):
        return None
    parts = {name: getattr(s, name) for name in ("batch", "rest") if getattr(s, name).status != ABSENT}
    unfinished = {name for name, r in parts.items() if r.status not in (ANSWERED, DONE) and not r.saved}
    held = unfinished | {name for name, r in parts.items() if owes(r) or r.saved}
    left = sum(r.counted for r in parts.values())  # the requests that left, as asked_times counts them
    for gone in ((), ("batch",), ("rest",)):
        in_line, sends = held.difference(gone), unfinished.difference(gone)
        if not in_line:
            continue  # the preview names no source, so there is no press
        checked = unfinished if broken == "refusal-asks-unfinished" else sends

        def refused(seen: int, checked: set[str] = checked) -> bool:
            return bool(checked) and left > seen and broken != "no-refusal"

        if refused(left if sends else 0):
            return f"FRESH_CONSENT_REFUSED gone={gone}: the consent of a new preview is refused, each time"
        if any(parts[name].http for name in sends) and not refused(0):
            return f"OLDER_CONSENT_SENDS gone={gone}: a consent from before the request sends the batch again"
    return None


def _writes(s: State, *, broken: str | None) -> Iterable[tuple[str, State]]:
    drop = broken == "drop-unread-answer"
    for part in ("batch", "rest"):
        r = getattr(s, part)
        if r.status == ANSWERED:
            if broken == "failed-write-drops-answer":
                failed = replace(r, status=REQ_FAILED, lost=True)
                yield (f"BROKEN {part}:Write fails three times, the batch fails", replace(s, **{part: failed}))
            yield (f"{part}:Write [_write_batch]", replace(s, **{part: replace(r, status=DONE)}))
            yield (
                f"{part}:Write, a file is unreadable [_write_batch, later]",
                replace(s, **{part: replace(r, status=DONE, kept=not drop, lost=drop)}),
            )
        if r.kept:
            yield (f"{part}:Write the kept part [_write_answers]", replace(s, **{part: replace(r, kept=False)}))


def _send_steps(s: State, name: str, r: Req, *, broken: str | None) -> Iterable[tuple[str, State]]:
    """Charge, mark sent, last check, call: separate steps, as in `_Counted` with the `count` of _name_regions and
    _run_batch. When the last check finds a source taken away, the mark and then the charge are taken back."""

    def put(**values: object) -> State:
        new = replace(r, **values)
        return replace(s, **{name: new})

    if r.status == REQ_PENDING and broken == "send-before-charge":
        yield (f"BROKEN {name}:Call before the charge", put(status=FLIGHT, http=r.http + 1))
    if r.status == CHARGED:
        yield (f"{name}:MarkSent [status SENT]", put(status=MARKED, counted=True, counted_before=r.counted))
    if r.status == MARKED:
        yield (f"{name}:Call [walk]", put(status=FLIGHT, http=r.http + 1))
        yield (f"{name}:TakenAway [take_back, mark]", put(status=UNMARKED, counted=r.counted_before))
    if r.status == UNMARKED:
        yield (
            f"{name}:TakenAway [take_back, charge]",
            replace(put(status=REQ_PENDING), used=s.used - 1, charged=s.charged - 1),
        )
    if r.status == FLIGHT:
        # A naming answer is saved with its names in one row. A batch answer is saved with its state and what it was
        # asked with in one row, and written after.
        yield (f"{name}:Answer, its row is refused [_save_answer]", put(status=UNSAVED, unknown=False))
        if name == "naming":
            yield (f"{name}:Answer", put(status=DONE, unknown=False))
        else:
            if broken != "press-changes-answer":
                yield (f"{name}:Answer [_run_batch, one row]", put(status=ANSWERED, unknown=False))
            yield (f"{name}:Answer [row of an older version]", put(status=ANSWERED, unknown=False, asked=OLDER))
            older = put(status=AMBIGUOUS, unknown=False, saved=True, asked=OLDER)
            yield (f"{name}:Answer [older version, stopped before the state]", replace(older, job=PARTIAL))
        if name != "naming" and broken == "answer-before-state":
            yield (
                f"BROKEN {name}:Crash between the row of the answer and the row of its state",
                replace(put(status=AMBIGUOUS, unknown=False, lost=True), job=PARTIAL),
            )
        yield (f"{name}:ProviderError [status != ok]", put(status=REQ_FAILED, unknown=False))
        yield (f"{name}:Timeout [TIMED_OUT]", put(status=REQ_FAILED, unknown=True))
        if name != "naming" and r.retries > 0 and s.used < MAX_CALLS:
            # walk_json (batches only; naming uses walk): a reply that is not JSON is a known outcome;
            # charge() pays, then it calls again.
            yield (
                f"{name}:NotJsonRetry [walk_json charge]",
                replace(put(http=r.http + 1, retries=r.retries - 1), used=s.used + 1, charged=s.charged + 1),
            )


def successors(s: State, *, broken: str | None) -> Iterable[tuple[str, State]]:
    """The steps from s, where a run that a person cancelled ends as CANCELLED."""
    if s.job in (PENDING, RUNNING, PARTIAL, WAITING) and not s.cancel:
        yield ("Cancel [cancel]", replace(s, cancel=True) if s.job == RUNNING else THE_CANCELLED)
    if s.cancel and s.job == PENDING:
        yield ("Process: cancelled [process]", THE_CANCELLED)
        return
    for step, nxt in _steps(s, broken=broken):
        answered = any(getattr(nxt, n).status == ANSWERED != getattr(s, n).status for n in ("batch", "rest"))
        # A crash is no end of the run: recover puts the job back in line, and process then ends it.
        # An older version did not end a run whose answer was lost in a crash.
        ended = nxt.job == WAITING or nxt.job == PENDING and not step.startswith("Crash")
        ended = ended or nxt.job == PARTIAL and "older version" not in step
        if s.cancel and s.job == RUNNING and (ended or answered):
            yield (f"{step}, cancelled [_stop_if_cancelled]", THE_CANCELLED)
        else:
            yield (step, nxt)


def _steps(s: State, *, broken: str | None) -> Iterable[tuple[str, State]]:
    n = s.naming
    # The batches run in order: `rest` comes after the batch it was set aside from.
    name = "rest" if s.batch.status in (ANSWERED, DONE, REQ_FAILED) and s.rest.status != ABSENT else "batch"
    b = getattr(s, name)

    def put(b: Req) -> dict[str, Req]:
        return {name: b}

    reset = "Reset or restore of the personal files [leave_to_the_person]"
    if s.job == PENDING:
        yield ("Process:start [process]", replace(s, job=RUNNING, waits=False))
        yield (reset, replace(s, job=WAITING, waits=False, reset=True))

    stopped = s.job in (PARTIAL, FAILED, WAITING)
    if stopped and not s.reset and not s.cancel and (owes(s.batch) or owes(s.rest)):
        yield (reset, replace(s, reset=True))
    alone = (not s.reset or broken == "write-after-reset") and (not s.cancel or broken == "write-after-cancel")
    if stopped and broken != "only-a-person-writes" and alone:
        for step, nxt in _writes(s, broken=broken):
            yield (f"{step}, the job waits for a person [_write_owed]", nxt)

    refused = next((x for x in ("naming", "batch", "rest") if getattr(s, x).status == UNSAVED), None)
    if refused:
        r = getattr(s, refused)
        names = refused == "naming"
        if broken == "refused-row-drops-answer":
            dropped = replace(r, status=REQ_FAILED, lost=True)
            yield (f"BROKEN {refused}:The run ends without the answer", replace(s, job=FAILED, **{refused: dropped}))
        saved_now = replace(r, status=DONE if names else ANSWERED)
        yield (f"{refused}:Its row is saved [_end_broken_runs]", replace(s, job=PENDING, **{refused: saved_now}))
        # The stored row says that the request is out, as for a crash before the answer.
        gone = replace(r, status=FLIGHT if names else AMBIGUOUS, unknown=True)
        after = PENDING if names else PARTIAL
        yield ("Crash+Recover: the answer in memory is gone [recover]", replace(s, job=after, **{refused: gone}))
        return

    if s.job == RUNNING:
        yield from _writes(s, broken=broken)
        saved = [r for r in (s.batch, s.rest) if owes(r)]
        if saved and all(r.status in (DONE, REQ_FAILED, ABSENT, ANSWERED) for r in (s.batch, s.rest)):
            yield ("WaitsForFile with a saved answer [process, file_unreadable]", replace(s, job=PENDING))
        if n.status == REQ_PENDING:
            if MAX_CALLS - s.used <= 1:
                yield ("naming:Skip calls_used_up", replace(s, naming=replace(n, status=REQ_FAILED)))
            else:
                yield (
                    "naming:Charge [_charge]",
                    replace(s, naming=replace(n, status=CHARGED), used=s.used + 1, charged=s.charged + 1),
                )
        if n.status in (REQ_PENDING, DONE, REQ_FAILED) and b.status == REQ_PENDING:
            yield ("Stop before the next request [stop, process]", replace(s, job=PENDING))
        if n.status in (*NOT_OUT, MARKED):
            yield ("naming:NotSent [READ_FAILED]", replace(s, naming=replace(n, status=REQ_FAILED)))
        yield from _send_steps(s, "naming", n, broken=broken)
        if n.status == FLIGHT:
            yield (
                "naming:Exception [request_outcome_unknown]",
                replace(s, naming=replace(n, status=REQ_FAILED, unknown=True)),
            )

        if n.status in (DONE, REQ_FAILED):
            if b.status == REQ_PENDING:
                if name == "batch" and s.rest.status == ABSENT:
                    rest = replace(Req(), counted=b.counted)
                    yield (f"{name}:SetAside [_set_aside, before the send]", replace(s, rest=rest))
                if s.used >= MAX_CALLS:
                    yield (f"{name}:Wait calls_used_up [_wait]", replace(s, job=WAITING))
                    if broken == "overdraw":
                        yield (
                            "BROKEN batch:Charge with no call left",
                            replace(s, **put(replace(b, status=CHARGED)), used=s.used + 1, charged=s.charged + 1),
                        )
                else:
                    yield (
                        f"{name}:Charge [_charge]",
                        replace(s, **put(replace(b, status=CHARGED)), used=s.used + 1, charged=s.charged + 1),
                    )
                yield (f"{name}:WaitsForFile [file_unreadable]", replace(s, job=PENDING))
                yield (f"{name}:WaitsForModel [waits_for_model]", replace(s, job=PENDING, waits=True))
            if b.status in NOT_OUT:
                yield (f"{name}:NotSent [READ_FAILED]", replace(s, **put(replace(b, status=REQ_FAILED))))
            if b.status == MARKED:
                yield (
                    f"{name}:NotSent, mark not taken back [READ_FAILED]",
                    replace(s, **put(replace(b, status=REQ_FAILED, counted=b.counted_before))),
                )
            last = name == "rest" or s.rest.status == ABSENT
            yield from _send_steps(s, name, b, broken=broken)
            if broken == "set-aside-after-send" and name == "batch" and b.status == FLIGHT and s.rest.status == ABSENT:
                # A source whose file is lost before the second try was in the first request, which was paid.
                rest = Req(unknown=True, counted=True)
                yield ("BROKEN batch:SetAside a source that was sent", replace(s, rest=rest))
            if b.status == FLIGHT:
                yield (
                    f"{name}:Exception [_ambiguous, PARTIAL]",
                    replace(s, job=PARTIAL, **put(replace(b, status=AMBIGUOUS, unknown=True))),
                )
            if last and b.status in (DONE, REQ_FAILED) and not saved:
                failed = REQ_FAILED in (s.batch.status, s.rest.status)
                yield ("Finish [_finish]", replace(s, job=FAILED if failed else SUCCEEDED))

        if b.status in SENT_LIKE:
            yield (
                "Crash+Recover: batch sent [recover -> PARTIAL]",
                replace(s, job=PARTIAL, **put(replace(b, status=AMBIGUOUS, unknown=b.status == FLIGHT))),
            )
        else:
            # What was charged and not marked stays charged; the next run charges again.
            yield (
                "Crash+Recover [recover -> PENDING]",
                replace(
                    s,
                    job=PENDING,
                    naming=replace(n, status=REQ_PENDING) if n.status in NOT_OUT else n,
                    **put(replace(b, status=REQ_PENDING) if b.status in NOT_OUT else b),
                ),
            )

    if s.job == PENDING and n.status in SENT_LIKE:
        yield (
            "naming:SeenSent -> failed ambiguous [_name_regions]",
            replace(s, naming=replace(n, status=REQ_FAILED, unknown=n.status == FLIGHT)),
        )
        if broken == "naming-resend" and n.status == FLIGHT and s.used < MAX_CALLS:
            yield (
                "BROKEN naming:SeenSent -> send again",
                replace(
                    s,
                    naming=replace(n, status=MARKED, unknown=n.status == FLIGHT),
                    used=s.used + 1,
                    charged=s.charged + 1,
                ),
            )
    if s.job == PENDING and b.status in (*SENT_LIKE, AMBIGUOUS):
        yield (
            f"{name}:SeenSent -> PARTIAL [process]",
            replace(s, job=PARTIAL, **put(replace(b, status=AMBIGUOUS, unknown=b.unknown or b.status == FLIGHT))),
        )

    if broken == "auto-resend" and s.job == PARTIAL and not s.cancel and b.status == AMBIGUOUS:
        yield (
            "BROKEN Recover resets ambiguous to pending",
            replace(s, job=PENDING, **put(replace(b, status=REQ_PENDING))),
        )

    def resumed(r: Req) -> Req:
        if r.status == ANSWERED and broken == "resume-resends-answer":
            return replace(r, status=REQ_PENDING, lost=True)
        if r.status in (ANSWERED, DONE, ABSENT):
            return r
        if r.saved and broken != "older-answer-resent":
            return replace(r, status=ANSWERED, saved=False)
        # resume-forgets-charge: _resume setting calls to 0, as before SAI-609 fix round 2
        counted = r.counted and broken != "resume-forgets-charge"
        return replace(
            r,
            status=REQ_PENDING,
            unknown=False,
            retries=NOT_JSON_RETRIES,
            counted=counted,
            saved=False,
            lost=r.lost or r.saved,
        )

    if s.owner_left > 0:
        base = replace(
            s,
            job=PENDING,
            waits=False,
            reset=False,
            cancel=False,
            batch=resumed(s.batch),
            rest=resumed(s.rest),
            owner_left=s.owner_left - 1,
        )
        if s.job in (FAILED, PARTIAL, WAITING):
            yield ("OwnerRetry same grant [retry]", base)
        if s.job in (FAILED, PARTIAL, WAITING) or s.job == PENDING and s.waits:
            # The names came from the sources the older consent named: another set asks for them again.
            names = replace(s.naming, status=REQ_PENDING, unknown=False)
            # The press may change the service, the consent and the names, so an older answer gets its own first.
            after = {STORED: STORED, OLDER: CHANGED if broken == "press-changes-answer" else STORED, CHANGED: CHANGED}
            pressed = replace(
                base,
                used=0,
                batch=replace(base.batch, asked=after[base.batch.asked]),
                rest=replace(base.rest, asked=after[base.rest.asked]),
            )
            yield ("Press new grant, same sources [_go_on, _with_saved_answers]", pressed)
            yield ("Press new grant, other sources [_go_on, naming again]", replace(pressed, naming=names))
        if broken == "press-takes-running-job" and s.job == RUNNING and b.status == FLIGHT:
            # The answer is still out and nobody was asked about sending it again.
            again = replace(b, status=REQ_PENDING, unknown=True)
            yield ("BROKEN Press goes on with a running job", replace(base, used=0, **{name: again}))


def explore(*, broken: str | None) -> tuple[bool, int, list[str] | None]:
    start = State()
    q: deque[tuple[State, list[str]]] = deque([(start, ["Start"])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        if (bad := invariant(cur)) is not None:
            return False, len(seen), path + [bad]
        if (bad := consent_rule_broken(cur, broken=broken)) is not None:
            return False, len(seen), path + [bad]
        nexts = list(successors(cur, broken=broken))
        if (bad := stuck(cur, nexts)) is not None:
            return False, len(seen), path + [bad]
        for name, nxt in nexts:
            if (bad := send_once_broken(cur, nxt)) is not None:
                return False, len(seen), path + [name, bad]
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, path + [name]))
    return True, len(seen), None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--broken",
        choices=[
            "auto-resend",
            "naming-resend",
            "send-before-charge",
            "overdraw",
            "resume-forgets-charge",
            "set-aside-after-send",
            "press-takes-running-job",
            "drop-unread-answer",
            "resume-resends-answer",
            "answer-before-state",
            "press-changes-answer",
            "only-a-person-writes",
            "write-after-cancel",
            "older-answer-resent",
            "failed-write-drops-answer",
            "refused-row-drops-answer",
            "write-after-reset",
            "refusal-asks-unfinished",
            "no-refusal",
        ],
        help="Add an illegal resend; the check must catch it",
    )
    p.add_argument(
        "--broken-auto-resend",
        action="store_const",
        const="auto-resend",
        dest="broken",
        help="Same as --broken auto-resend",
    )
    args = p.parse_args(argv)
    ok, n, cex = explore(broken=args.broken)
    if args.broken:
        if ok:
            print(f"FAIL(broken-{args.broken}): expected a counterexample; explored={n}")
            return 1
        print(f"PASS(broken-{args.broken}): checker caught the break; explored={n}")
        print("path:", " -> ".join(cex or []))
        return 0
    if not ok:
        print(f"FAIL(faithful): invariant violated; explored={n}")
        print("path:", " -> ".join(cex or []))
        return 1
    print(f"PASS(faithful): invariant holds in all reachable states; explored={n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
