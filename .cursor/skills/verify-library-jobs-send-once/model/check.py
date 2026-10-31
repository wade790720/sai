#!/usr/bin/env python3
"""BFS model of LibraryJobs send-once / ambiguous recover (LIBRARY-JOBS-001).

Callers: verify-library-jobs-send-once/SKILL.md (agents run this CLI).
Does not import sai product modules — models process/recover/retry decisions.
No data files. User instruction: "1. 要 2.要"
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Optional

NOT_SENT, SENT, ANSWERED, AMBIGUOUS = "not_sent", "sent", "answered", "ambiguous"
PENDING, RUNNING, PARTIAL, FAILED, SUCCEEDED = "pending", "running", "partial", "failed", "succeeded"


@dataclass(frozen=True)
class State:
    job: str
    call: str
    sends: int
    grant_used: int
    max_calls: int
    retries_left: int

    def key(self) -> tuple:
        return (self.job, self.call, self.sends, self.grant_used, self.retries_left)


def invariant(s: State) -> bool:
    if s.sends > s.grant_used:
        return False
    if s.sends > s.max_calls:
        return False
    return True


def transition_ok(prev: State, nxt: State) -> bool:
    """Send-once: send_count may rise only when the prior call status was not_sent."""
    if nxt.sends > prev.sends and prev.call != NOT_SENT:
        return False
    return True


def successors(s: State, *, broken_auto_resend: bool) -> Iterable[tuple[str, State]]:
    if s.job == PENDING and s.call == NOT_SENT and s.grant_used < s.max_calls:
        yield (
            "MarkSentAndCharge",
            State(RUNNING, SENT, s.sends + 1, s.grant_used + 1, s.max_calls, s.retries_left),
        )

    if s.job == RUNNING and s.call == SENT:
        yield ("AnswerArrives", State(SUCCEEDED, ANSWERED, s.sends, s.grant_used, s.max_calls, s.retries_left))
        yield ("CrashRecover", State(PARTIAL, AMBIGUOUS, s.sends, s.grant_used, s.max_calls, s.retries_left))
        yield ("ProcessWhileSentNoSend", State(PARTIAL, AMBIGUOUS, s.sends, s.grant_used, s.max_calls, s.retries_left))
        if broken_auto_resend and s.grant_used < s.max_calls:
            yield (
                "BrokenAutoResendFromRunning",
                State(RUNNING, SENT, s.sends + 1, s.grant_used + 1, s.max_calls, s.retries_left),
            )

    if s.job == PARTIAL and s.call in (SENT, AMBIGUOUS):
        yield ("ProcessAgainNoSend", State(PARTIAL, AMBIGUOUS, s.sends, s.grant_used, s.max_calls, s.retries_left))
        if broken_auto_resend and s.grant_used < s.max_calls:
            yield (
                "BrokenAutoResend",
                State(RUNNING, SENT, s.sends + 1, s.grant_used + 1, s.max_calls, s.retries_left),
            )

    if s.job == PARTIAL and s.call == AMBIGUOUS and s.retries_left > 0:
        yield (
            "OwnerRetry",
            State(PENDING, NOT_SENT, s.sends, s.grant_used, s.max_calls, s.retries_left - 1),
        )

    if s.job == PENDING and s.call == NOT_SENT and s.grant_used >= s.max_calls:
        yield ("GrantExhausted", State(FAILED, NOT_SENT, s.sends, s.grant_used, s.max_calls, s.retries_left))


def explore(*, broken_auto_resend: bool) -> tuple[bool, int, Optional[list[str]]]:
    start = State(PENDING, NOT_SENT, 0, 0, 2, 2)
    q: deque[tuple[State, list[str]]] = deque([(start, ["Start"])])
    seen: set[tuple] = {start.key()}
    explored = 0

    while q:
        cur, path = q.popleft()
        explored += 1
        if not invariant(cur):
            return False, explored, path + [f"INVARIANT_BROKEN sends={cur.sends} grant_used={cur.grant_used}"]
        for name, nxt in successors(cur, broken_auto_resend=broken_auto_resend):
            if not transition_ok(cur, nxt):
                return False, explored, path + [
                    name,
                    f"SEND_ONCE_BROKEN prior_call={cur.call} sends {cur.sends}->{nxt.sends}",
                ]
            k = nxt.key()
            if k in seen:
                continue
            seen.add(k)
            q.append((nxt, path + [name]))
    return True, explored, None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--broken-auto-resend",
        action="store_true",
        help="Inject illegal auto-resend edges; the check must detect a break",
    )
    args = p.parse_args(argv)
    ok, n, cex = explore(broken_auto_resend=args.broken_auto_resend)
    mode = "broken-auto-resend" if args.broken_auto_resend else "faithful"
    if args.broken_auto_resend:
        if ok:
            print(f"FAIL({mode}): expected a counterexample; explored={n}")
            return 1
        print(f"PASS({mode}): checker caught the break; explored={n}")
        print("path:", " → ".join(cex or []))
        return 0
    if not ok:
        print(f"FAIL({mode}): invariant violated; explored={n}")
        print("path:", " → ".join(cex or []))
        return 1
    print(f"PASS({mode}): invariant holds in all reachable states; explored={n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
