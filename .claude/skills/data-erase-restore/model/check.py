#!/usr/bin/env python3
"""BFS model of delete-all-data (sai/erase.py) and live restore (sai/backup.py), as of the sync commit in SKILL.md.

Two runtimes share one data folder: A on 8787 (the default port) and B on another port.
Each action is one step in the code, named in brackets; a crash can fall between any two.
A runtime holds its lock in data.runtimes/ from its first step until it stops or crashes,
and every start holds start.lock while it checks the marker and deletes, one at a time.
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

PORTS = {"A": 8787, "B": 18850}
RESTORE_PORTS = (8787,)  # backup.DEFAULT_PORTS; scripts/backup_data.py passes its --port, default 8787
DOWN, HELD, CHECKING, ERASING, UP = "down", "held", "checking", "erasing", "up"
# HELD: erase.hold took the runtime's lock; CHECKING and ERASING also hold start.lock.
# run_pending order: children of data/, then the before-restore copies, then the restoring copies, then the marker.
ERASE_STEPS = ("live", "aside", "staging", "marker")
# restore_backup(replace_live=True) order after verify_backup.
RESTORE_STEPS = ("check", "unpack", "aside", "cancel", "move")
MAX_RESTORES = 1


@dataclass(frozen=True)
class State:
    rt: tuple[tuple[str, str, int], ...] = (("A", DOWN, 0), ("B", DOWN, 0))  # (name, status, erase step)
    marker: bool = False  # data.erase-pending exists
    live: bool = True  # data/ holds the person's data
    aside: bool = False  # data.before-restore-* holds data
    staging: bool = False  # data.restoring-* holds data
    restore: int = -1  # index into RESTORE_STEPS of the next restore step; -1 = no restore running
    restores: int = 0


def up_ports(s: State) -> set[int]:
    return {PORTS[n] for n, st, _ in s.rt if st == UP}


def holders(s: State, but: str) -> set[str]:
    """What erase.runtimes(data_dir, but=port) sees: every other runtime whose lock is held."""
    return {n for n, st, _ in s.rt if st != DOWN and n != but}


def start_lock_free(s: State) -> bool:
    return all(st not in (CHECKING, ERASING) for _, st, _ in s.rt)


def set_rt(s: State, name: str, status: str, step: int = 0) -> State:
    return replace(s, rt=tuple((n, status, step) if n == name else (n, st, k) for n, st, k in s.rt))


def successors(s: State, *, broken: str | None, scope: str = "all") -> Iterable[tuple[str, State]]:
    for name, status, step in s.rt:
        if status == DOWN:
            if broken == "no-hold":
                yield (f"{name}:start without a lock [serve]", set_rt(s, name, HELD))
            else:
                yield (f"{name}:start, lock taken [serve -> erase.hold]", set_rt(s, name, HELD))
        elif status == HELD:
            if start_lock_free(s) or broken == "no-start-lock":
                yield (f"{name}:start.lock taken [_erase_if_requested -> erase.starting]", set_rt(s, name, CHECKING))
            yield (f"{name}:crash while starting", set_rt(s, name, DOWN))
        elif status == CHECKING:
            others = set() if broken == "no-hold" else holders(s, name)
            if not s.marker:
                yield (f"{name}:nothing pending, stores open [_erase_if_requested]", set_rt(s, name, UP))
            elif others:
                yield (
                    f"{name}:{sorted(others)} in the way, marker kept, stores open [erase.runtimes]",
                    set_rt(s, name, UP),
                )
            else:
                yield (f"{name}:no other runtime holds a lock [erase.runtimes]", set_rt(s, name, ERASING, 0))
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
            yield (f"{name}:erase {what} [run_pending]", set_rt(nxt, name, UP if done else ERASING, step + 1))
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
    if step == "check":
        ports = set(RESTORE_PORTS)
        if up_ports(s) & ports:
            yield (f"restore refused: a runtime answers on {sorted(ports)} [runtime_listening]", replace(s, restore=-1))
        else:
            yield (f"restore: nobody listens on {sorted(ports)} [runtime_listening]", replace(s, restore=after))
        return
    if step == "unpack":
        nxt = replace(s, staging=True)
    elif step == "aside":
        nxt = replace(s, aside=s.aside or s.live, live=False)
    elif step == "cancel":
        nxt = replace(s, marker=False)
    else:
        nxt = replace(s, live=True, staging=False)
    yield (f"restore: {step} [restore_backup]", replace(nxt, restore=after))
    yield ("restore: process stops", replace(s, restore=-1))


def changed_under(prev: State, nxt: State, name: str) -> str | None:
    """Data deleted or replaced while a runtime other than the actor is up."""
    others = {n for n, st, _ in prev.rt if st == UP and not name.startswith(f"{n}:")}
    if prev.live and not nxt.live and others:
        return f"DELETED_UNDER_RUNTIME: data/ changed while {sorted(others)} had it open"
    return None


def erase_incomplete(prev: State, nxt: State, name: str) -> str | None:
    """run_pending cleared the marker while the person's data is still on disk."""
    if "erase marker" in name and prev.marker and not nxt.marker and (nxt.live or nxt.aside or nxt.staging):
        return "ERASE_INCOMPLETE: the marker is gone, data remains, and no start will try again"
    return None


ROOT = Path(__file__).resolve().parents[4]
# Text in the code that each modeled step stands for, in the order the model runs them.
SOURCE_ORDER = [
    (
        "sai/erase.py",
        "def run_pending",
        ["_remove(child, keep)", ".before-restore-*", ".restoring-*", "cancel(data_dir)"],
    ),
    (
        "sai/backup.py",
        "def restore_backup",
        [
            "runtime_listening(ports)",
            "out.write_bytes",
            "target.rename(",
            "erase.cancel(target)",
            "shutil.move(str(staging)",
        ],
    ),
    (
        "sai/runtime/server.py",
        "def serve(",
        ["erase.hold(get_data_dir(), port)", "_erase_if_requested(port)", "_build_core("],
    ),
    (
        "sai/runtime/server.py",
        "def _erase_if_requested",
        [
            "with erase.starting(data_dir)",
            "erase.is_pending(data_dir)",
            "erase.runtimes(data_dir, but=port)",
            "erase.run_pending(data_dir)",
        ],
    ),
]
SOURCE_VALUES = {"sai/backup.py": ["DEFAULT_PORTS = (8787,)"]}


def stale_against_code() -> list[str]:
    """Places where the code no longer reads the way the model assumes."""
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
    for rel, values in SOURCE_VALUES.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        problems += [f"{rel}: {v} changed" for v in values if v not in text]
    return problems


def explore(*, broken: str | None, scope: str = "all", one_runtime: bool = False) -> tuple[bool, int, list[str] | None]:
    start = State(rt=(("A", DOWN, 0),)) if one_runtime else State()
    q: deque[tuple[State, list[str]]] = deque([(start, ["Start"])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        for name, nxt in successors(cur, broken=broken, scope=scope):
            if (bad := changed_under(cur, nxt, name) or erase_incomplete(cur, nxt, name)) is not None:
                return False, len(seen), path + [name, bad]
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, path + [name]))
    return True, len(seen), None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--broken", choices=["marker-first", "no-hold", "no-start-lock"], help="Break the code; the check must catch it"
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
