#!/usr/bin/env python3
"""BFS model of LibraryJobs send-once (LIBRARY-JOBS-001), as of the sync commit in SKILL.md.

One organise job with a region-naming request, one batch request, and a second batch for the part of the first whose
file could not be read (`rest`), all under one grant.
Each action below is one append (or one HTTP call) in sai/knowledge/library_jobs.py; the
name in brackets is the code that does it.
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace

PENDING, RUNNING, PARTIAL, FAILED, WAITING, SUCCEEDED = (
    "PENDING",
    "RUNNING",
    "PARTIAL",
    "FAILED",
    "WAITING",
    "SUCCEEDED",
)
# A request's progress. CHARGED = the grant row is written and the job row still says "pending", MARKED = the "sent" row
# is written too, FLIGHT = the HTTP call is out ("sent" as well), UNMARKED = the "sent" row is taken back and the charge
# is not yet.
REQ_PENDING, CHARGED, MARKED, FLIGHT, UNMARKED = "pending", "charged", "marked", "flight", "unmarked"
DONE, REQ_FAILED, AMBIGUOUS = "done", "failed", "ambiguous"
SENT_LIKE = (MARKED, FLIGHT)
NOT_OUT = (REQ_PENDING, CHARGED, UNMARKED)  # what a restart finds as "pending"

MAX_CALLS = 2
OWNER_ACTIONS = 2  # Owner retries or presses (each may bring a new grant)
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


@dataclass(frozen=True)
class State:
    job: str = PENDING
    naming: Req = Req()
    batch: Req = Req()
    rest: Req = Req(status=ABSENT)
    waits: bool = False  # PENDING because no model can answer: a press goes on with this job
    used: int = 0  # used_calls of the grant attached now
    charged: int = 0  # charges across every grant
    owner_left: int = OWNER_ACTIONS


def http_total(s: State) -> int:
    return s.naming.http + s.batch.http + s.rest.http


def invariant(s: State) -> str | None:
    if s.used > MAX_CALLS:
        return f"GRANT_OVERDRAWN used={s.used} max={MAX_CALLS}"
    if http_total(s) > s.charged:
        return f"SEND_NOT_CHARGED http={http_total(s)} charged={s.charged}"
    for name in ("batch", "rest"):
        b = getattr(s, name)
        if (s.job in (FAILED, PARTIAL, WAITING) or s.waits) and b.status != DONE and b.http and not b.counted:
            return f"RESEND_NOT_ANNOUNCED {name} {b.status} http={b.http}: a resume sends it again unannounced"
    return None


def send_once_broken(prev: State, nxt: State) -> str | None:
    for name in ("naming", "batch", "rest"):
        a, b = getattr(prev, name), getattr(nxt, name)
        if b.http > a.http and a.unknown:
            return f"SEND_ONCE_BROKEN {name}: resent after an unknown outcome without the Owner"
    return None


def _send_steps(s: State, name: str, r: Req, *, then: str, broken: str | None) -> Iterable[tuple[str, State]]:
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
        yield (f"{name}:Answer", replace(put(status=DONE, unknown=False), job=then if then else s.job))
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
    n = s.naming
    # The batches run in order: `rest` comes after the batch it was set aside from.
    name = "rest" if s.batch.status in (DONE, REQ_FAILED) and s.rest.status != ABSENT else "batch"
    b = getattr(s, name)

    def put(b: Req) -> dict[str, Req]:
        return {name: b}

    if s.job == PENDING:
        yield ("Process:start [process]", replace(s, job=RUNNING, waits=False))

    if s.job == RUNNING:
        if n.status == REQ_PENDING:
            if MAX_CALLS - s.used <= 1:
                yield ("naming:Skip calls_used_up", replace(s, naming=replace(n, status=REQ_FAILED)))
            else:
                yield (
                    "naming:Charge [_charge]",
                    replace(s, naming=replace(n, status=CHARGED), used=s.used + 1, charged=s.charged + 1),
                )
        if n.status in (*NOT_OUT, MARKED):
            yield ("naming:NotSent [READ_FAILED]", replace(s, naming=replace(n, status=REQ_FAILED)))
        yield from _send_steps(s, "naming", n, then="", broken=broken)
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
            yield from _send_steps(
                s, name, b, then=SUCCEEDED if last and s.batch.status != REQ_FAILED else "", broken=broken
            )
            if broken == "set-aside-after-send" and name == "batch" and b.status == FLIGHT and s.rest.status == ABSENT:
                # A source whose file is lost before the second try was in the first request, which was paid.
                rest = Req(unknown=True, counted=True)
                yield ("BROKEN batch:SetAside a source that was sent", replace(s, rest=rest))
            if b.status == FLIGHT:
                yield (
                    f"{name}:Exception [_ambiguous, PARTIAL]",
                    replace(s, job=PARTIAL, **put(replace(b, status=AMBIGUOUS, unknown=True))),
                )
            if last and REQ_FAILED in (s.batch.status, s.rest.status) and b.status in (DONE, REQ_FAILED):
                yield ("Finish batches_failed [_finish]", replace(s, job=FAILED))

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

    if broken == "auto-resend" and s.job == PARTIAL and b.status == AMBIGUOUS:
        yield (
            "BROKEN Recover resets ambiguous to pending",
            replace(s, job=PENDING, **put(replace(b, status=REQ_PENDING))),
        )

    def resumed(r: Req) -> Req:
        if r.status in (DONE, ABSENT):
            return r
        # resume-forgets-charge: _resume setting calls to 0, as before SAI-609 fix round 2
        counted = r.counted and broken != "resume-forgets-charge"
        return replace(r, status=REQ_PENDING, unknown=False, retries=NOT_JSON_RETRIES, counted=counted)

    if s.owner_left > 0:
        base = replace(
            s, job=PENDING, waits=False, batch=resumed(s.batch), rest=resumed(s.rest), owner_left=s.owner_left - 1
        )
        if s.job in (FAILED, PARTIAL, WAITING):
            yield ("OwnerRetry same grant [retry]", base)
        if s.job in (FAILED, PARTIAL, WAITING) or s.job == PENDING and s.waits:
            # The names came from the sources the older consent named: another set asks for them again.
            names = replace(s.naming, status=REQ_PENDING, unknown=False)
            yield ("Press new grant, same sources [_go_on]", replace(base, used=0))
            yield ("Press new grant, other sources [_go_on, naming again]", replace(base, used=0, naming=names))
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
        for name, nxt in successors(cur, broken=broken):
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
