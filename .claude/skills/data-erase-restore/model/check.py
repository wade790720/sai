#!/usr/bin/env python3
"""BFS model of delete-all-data (sai/erase.py) and live restore (sai/backup.py), as of the sync commit in SKILL.md.

Two starts share one data folder, by any name (erase.real): A on 8787 (the default port) and B on another port.
Each action is one step in the code, named in brackets; a crash can fall between any two.
A start holds start.lock while it looks for another Sai, takes its own lock in data.runtimes/,
checks the marker and deletes. It is refused when another Sai holds a lock. The one that runs
keeps its lock until it stops or crashes.
A live restore holds start.lock from its check of the runtime locks until data/ is replaced.
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

PORTS = {"A": 8787, "B": 18850}
DOWN, LOOKING, CLEAR, HELD, ERASING, UP = "down", "looking", "clear", "held", "erasing", "up"
# LOOKING: start.lock taken. CLEAR: erase.hold saw no other lock. HELD: it took its own. ERASING: the marker was there.
STARTING = (LOOKING, CLEAR, HELD, ERASING)
# run_pending order: children of data/, then the before-restore copies, then the restoring copies, then the marker.
ERASE_STEPS = ("live", "aside", "staging", "marker")
# restore_backup(replace_live=True) order after verify_backup; every step after "lock" holds start.lock.
RESTORE_STEPS = ("lock", "check", "unpack", "aside", "cancel", "move")
MAX_RESTORES = 1


@dataclass(frozen=True)
class State:
    rt: tuple[tuple[str, str, int], ...] = (("A", DOWN, 0), ("B", DOWN, 0))
    marker: bool = False  # data.erase-pending exists
    live: bool = True  # data/ holds the person's data
    aside: bool = False  # data.before-restore-* holds data
    staging: bool = False  # data.restoring-* holds data
    restore: int = -1
    restores: int = 0


def holders(s: State) -> set[str]:
    """What erase.runtimes(data_dir) sees: every runtime whose lock is held."""
    return {n for n, st, _ in s.rt if st in (HELD, ERASING, UP)}


def restore_holds_start_lock(s: State, broken: str | None) -> bool:
    return s.restore > 0 and broken != "restore-no-lock"


def start_lock_free(s: State, broken: str | None) -> bool:
    return all(st not in STARTING for _, st, _ in s.rt) and not restore_holds_start_lock(s, broken)


def set_rt(s: State, name: str, status: str, step: int = 0) -> State:
    return replace(s, rt=tuple((n, status, step) if n == name else (n, st, k) for n, st, k in s.rt))


def successors(s: State, *, broken: str | None, scope: str = "all") -> Iterable[tuple[str, State]]:
    for name, status, step in s.rt:
        if status == DOWN:
            if start_lock_free(s, broken) or broken == "no-start-lock":
                yield (f"{name}:start.lock taken [_open_data -> erase.starting]", set_rt(s, name, LOOKING))
        elif status == LOOKING:
            others = holders(s)
            if broken == "same-port-only":
                others = set()
            if others:
                yield (f"{name}:refused, {sorted(others)} runs [erase.hold -> AlreadyOpen]", set_rt(s, name, DOWN))
            else:
                yield (f"{name}:no other runtime holds a lock [erase.hold -> runtimes]", set_rt(s, name, CLEAR))
            yield (f"{name}:crash while looking", set_rt(s, name, DOWN))
        elif status == CLEAR:
            yield (f"{name}:lock taken [erase.hold -> _take]", set_rt(s, name, HELD))
            yield (f"{name}:crash before its lock", set_rt(s, name, DOWN))
        elif status == HELD:
            if s.marker:
                yield (f"{name}:marker found [run_pending]", set_rt(s, name, ERASING, 0))
            else:
                yield (f"{name}:nothing pending, stores open [_erase_if_requested]", set_rt(s, name, UP))
            yield (f"{name}:crash while checking", set_rt(s, name, DOWN))
        elif status == ERASING:
            what = ERASE_STEPS[step]
            if broken == "marker-first":
                what = ("marker", "live", "aside", "staging")[step]
            nxt = s
            if what == "live":
                nxt = replace(s, live=False)
            elif what == "aside":
                nxt = replace(s, aside=False)
            elif what == "staging":
                nxt = replace(s, staging=False)
            else:
                nxt = replace(s, marker=False)
            done = step + 1 == len(ERASE_STEPS)
            yield (
                f"{name}:erase {what} [run_pending]",
                set_rt(nxt, name, UP if done else ERASING, 0 if done else step + 1),
            )
            yield (f"{name}:a file is in use, marker kept, stores open [_erase_if_requested]", set_rt(s, name, UP))
            yield (f"{name}:crash while erasing", set_rt(s, name, DOWN))
        else:
            yield (
                f"{name}:delete all data in Settings [POST /v1/data/erase -> erase.request]",
                replace(s, marker=True),
            )
            if s.marker:
                yield (f"{name}:cancel in Settings [DELETE /v1/data/erase]", replace(s, marker=False))
            yield (f"{name}:stop", set_rt(s, name, DOWN))
    if scope != "erase":
        yield from restore_steps(s, broken=broken)


def restore_steps(s: State, *, broken: str | None) -> Iterable[tuple[str, State]]:
    if s.restore == -1:
        if s.restores < MAX_RESTORES:
            yield (
                "restore --replace-live starts [scripts/backup_data.py]",
                replace(s, restore=0, restores=s.restores + 1),
            )
        return
    step = RESTORE_STEPS[s.restore]
    after = s.restore + 1 if s.restore + 1 < len(RESTORE_STEPS) else -1
    if step == "lock":
        if broken == "restore-no-lock":
            yield ("restore: goes on without start.lock [restore_backup]", replace(s, restore=after))
        elif start_lock_free(s, broken):
            yield ("restore: start.lock taken [restore_backup -> erase.starting]", replace(s, restore=after))
        yield ("restore: process stops", replace(s, restore=-1))
        return
    if step == "check":
        live = holders(s)
        if broken == "restore-one-port":
            live = {n for n in live if PORTS[n] == 8787}
        if live:
            yield (f"restore refused: {sorted(live)} hold a lock [erase.runtimes]", replace(s, restore=-1))
        else:
            yield ("restore: no runtime holds a lock [erase.runtimes]", replace(s, restore=after))
        yield ("restore: process stops", replace(s, restore=-1))
        return
    if step == "unpack":
        nxt = replace(s, staging=True)
    elif step == "aside":
        nxt = replace(s, aside=s.aside or s.live, live=False)
    elif step == "cancel":
        nxt = replace(s, marker=False)
    else:
        nxt = replace(s, live=True, staging=False)
    yield (f"restore: {step} [_unpack]", replace(nxt, restore=after))
    yield ("restore: process stops", replace(s, restore=-1))


def changed_under(prev: State, nxt: State, name: str) -> str | None:
    others = {n for n, st, _ in prev.rt if st == UP and not name.startswith(f"{n}:")}
    if prev.live and not nxt.live and others:
        return f"DELETED_UNDER_RUNTIME: data/ changed while {sorted(others)} had it open"
    return None


def two_open(nxt: State) -> str | None:
    open_ = [n for n, st, _ in nxt.rt if st in (ERASING, UP)]
    return f"TWO_OPEN: {open_} have the same data open" if len(open_) > 1 else None


def erase_incomplete(prev: State, nxt: State, name: str) -> str | None:
    if "erase marker" in name and prev.marker and not nxt.marker and (nxt.live or nxt.aside or nxt.staging):
        return "ERASE_INCOMPLETE: the marker is gone, data remains, and no start will try again"
    return None


ROOT = Path(__file__).resolve().parents[4]
SOURCE_ORDER = [
    (
        "sai/erase.py",
        "def run_pending",
        ["_remove(child, keep)", ".before-restore-*", ".restoring-*", "cancel(data_dir)"],
    ),
    (
        "sai/backup.py",
        "def restore_backup",
        ["with erase.starting(target)", "erase.runtimes(target)", "_unpack(archive, target, replace_live=True"],
    ),
    (
        "sai/backup.py",
        "def _unpack",
        ["out.write_bytes", "target.rename(", "erase.cancel(target)", "shutil.move(str(staging)"],
    ),
    (
        "sai/runtime/server.py",
        "def serve(",
        ["_open_data(port)", "_build_core("],
    ),
    (
        "sai/runtime/server.py",
        "def _open_data",
        ["with erase.starting(data_dir)", "erase.hold(data_dir, port)", "_erase_if_requested()", "sys.exit("],
    ),
    ("sai/erase.py", "def hold", ["runtimes(data_dir)", "_take(", "raise AlreadyOpen("]),
    ("sai/erase.py", "def _take", ["try_lock("]),
]
SOURCE_INSIDE = [
    ("sai/runtime/server.py", "with erase.starting(data_dir)", "erase.hold(data_dir, port)"),
    ("sai/runtime/server.py", "with erase.starting(data_dir)", "_erase_if_requested()"),
    ("sai/backup.py", "with erase.starting(target)", "_unpack(archive, target, replace_live=True"),
]


def inside_block(text: str, head: str, step: str) -> bool:
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if head in line), None)
    if start is None:
        return False
    indent = len(lines[start]) - len(lines[start].lstrip())
    for line in lines[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            return False
        if step in line:
            return True
    return False


def stale_against_code() -> list[str]:
    problems = []
    for rel, start, steps in SOURCE_ORDER:
        text = (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
        body = text[text.find(start) :]
        end = body.find("\ndef ", 1)
        body = body[:end] if end > 0 else body
        at = [body.find(step) for step in steps]
        missing = [step for step, i in zip(steps, at) if i < 0]
        if start not in text or missing:
            problems.append(f"{rel} {start}: not found {missing or start}")
        elif at != sorted(at):
            problems.append(f"{rel} {start}: steps are in another order than the model's {steps}")
    for rel, head, step in SOURCE_INSIDE:
        if not inside_block((ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n"), head, step):
            problems.append(f"{rel}: {step} is not inside {head}")
    return problems


def explore(*, broken: str | None, scope: str = "all", one_runtime: bool = False) -> tuple[bool, int, list[str] | None]:
    start = State(rt=(("A", DOWN, 0),)) if one_runtime else State()
    q: deque[tuple[State, list[str]]] = deque([(start, ["Start"])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        for name, nxt in successors(cur, broken=broken, scope=scope):
            if (bad := changed_under(cur, nxt, name) or two_open(nxt) or erase_incomplete(cur, nxt, name)) is not None:
                return False, len(seen), path + [name, bad]
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, path + [name]))
    return True, len(seen), None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--broken",
        choices=["marker-first", "same-port-only", "no-start-lock", "restore-no-lock", "restore-one-port"],
        help="Break the code; the check must catch it",
    )
    p.add_argument("--scope", choices=["all", "erase"], default="all", help="erase: leave restore out")
    p.add_argument("--one-runtime", action="store_true", help="only runtime A, on 8787")
    args = p.parse_args(argv)
    if stale := stale_against_code():
        print("MODEL_STALE: the code changed under the model; update model/check.py (see SKILL.md)")
        print("\n".join(stale))
        return 2
    ok, n, cex = explore(broken=args.broken, scope=args.scope, one_runtime=args.one_runtime)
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
