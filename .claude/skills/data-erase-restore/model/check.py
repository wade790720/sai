#!/usr/bin/env python3
"""BFS model of delete-all-data (sai/erase.py) and live restore (sai/backup.py), as of the sync commit in SKILL.md.

Two runtimes share one data folder: A on 8787 (the default port) and B on another port.
Each action is one step in the code, named in brackets; a crash can fall between any two.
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
DOWN, ERASING, UP = "down", "erasing", "up"
# run_pending order: children of data/, then the before-restore copies, then the restoring copies, then the marker.
ERASE_STEPS = ("live", "aside", "staging", "marker")
# restore_backup(replace_live=True) order after verify_backup.
RESTORE_STEPS = ("check", "unpack", "aside", "cancel", "move")
MAX_RESTORES = 1


@dataclass(frozen=True)
class State:
    rt: tuple[tuple[str, str, int], ...] = (("A", DOWN, 0), ("B", DOWN, 0))  # (name, status, erase step)
    marker: frozenset[int] | None = None  # data.erase-pending and the ports written in it
    live: bool = True  # data/ holds the person's data
    aside: bool = False  # data.before-restore-* holds data
    staging: bool = False  # data.restoring-* holds data
    restore: int = -1  # index into RESTORE_STEPS of the next restore step; -1 = no restore running
    restores: int = 0


def up_ports(s: State) -> set[int]:
    return {PORTS[n] for n, st, _ in s.rt if st == UP}


def set_rt(s: State, name: str, status: str, step: int = 0) -> State:
    return replace(s, rt=tuple((n, status, step) if n == name else (n, st, k) for n, st, k in s.rt))


def successors(s: State, *, broken: str | None, scope: str = "all", known: bool = False) -> Iterable[tuple[str, State]]:
    for name, status, step in s.rt:
        port = PORTS[name]
        if status == DOWN:
            if s.marker is None:
                yield (f"{name}:start, nothing pending [serve]", set_rt(s, name, UP))
            else:
                checked = {port} if broken == "check-own-port-only" else {port, *s.marker}
                if up_ports(s) & checked:
                    marker = s.marker | {port}
                    yield (
                        f"{name}:start, a runtime is in the way, port added [_erase_if_requested -> request]",
                        set_rt(replace(s, marker=marker), name, UP),
                    )
                else:
                    yield (
                        f"{name}:start, nobody listens on {sorted(checked)} [_erase_if_requested]",
                        set_rt(s, name, ERASING, 0),
                    )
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
                nxt = replace(s, marker=None)
            done = step + 1 == len(ERASE_STEPS)
            yield (f"{name}:erase {what} [run_pending]", set_rt(nxt, name, UP if done else ERASING, step + 1))
            yield (f"{name}:crash while erasing", set_rt(s, name, DOWN))
        else:
            yield (
                f"{name}:delete all data in Settings [POST /v1/data/erase -> erase.request]",
                # --assume-known-runtimes: every runtime up at the request is written in the marker.
                replace(s, marker=(s.marker or frozenset()) | ({port} | up_ports(s) if known else {port})),
            )
            if s.marker is not None:
                yield (f"{name}:cancel in Settings [DELETE /v1/data/erase]", replace(s, marker=None))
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
        nxt = replace(s, marker=None)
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
    if (
        "erase marker" in name
        and prev.marker is not None
        and nxt.marker is None
        and (nxt.live or nxt.aside or nxt.staging)
    ):
        return "ERASE_INCOMPLETE: the marker is gone, data remains, and no start will try again"
    return None


ROOT = Path(__file__).resolve().parents[4]
# Text in the code that each modeled step stands for, in the order the model runs them.
SOURCE_ORDER = {
    "sai/erase.py": (
        "def run_pending",
        ["_remove(child, keep)", ".before-restore-*", ".restoring-*", "cancel(data_dir)"],
    ),
    "sai/backup.py": (
        "def restore_backup",
        [
            "runtime_listening(ports)",
            "out.write_bytes",
            "target.rename(",
            "erase.cancel(target)",
            "shutil.move(str(staging)",
        ],
    ),
    "sai/runtime/server.py": (
        "def _erase_if_requested",
        [
            "runtime_listening([port, *erase.ports_in_use(data_dir)])",
            "erase.request(data_dir, port)",
            "erase.run_pending(data_dir)",
        ],
    ),
}
SOURCE_VALUES = {"sai/backup.py": ["DEFAULT_PORTS = (8787,)"]}


def stale_against_code() -> list[str]:
    """Places where the code no longer reads the way the model assumes."""
    problems = []
    for rel, (start, steps) in SOURCE_ORDER.items():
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


def explore(
    *, broken: str | None, scope: str = "all", one_runtime: bool = False, known: bool = False
) -> tuple[bool, int, list[str] | None]:
    start = State(rt=(("A", DOWN, 0),)) if one_runtime else State()
    q: deque[tuple[State, list[str]]] = deque([(start, ["Start"])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        for name, nxt in successors(cur, broken=broken, scope=scope, known=known):
            if (bad := changed_under(cur, nxt, name) or erase_incomplete(cur, nxt, name)) is not None:
                return False, len(seen), path + [name, bad]
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, path + [name]))
    return True, len(seen), None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--broken", choices=["marker-first", "check-own-port-only"], help="Break the code; the check must catch it"
    )
    p.add_argument("--scope", choices=["all", "erase"], default="all", help="erase: leave restore out")
    p.add_argument("--one-runtime", action="store_true", help="only runtime A, on 8787")
    p.add_argument(
        "--assume-known-runtimes", action="store_true", help="every runtime up at the request is in the marker"
    )
    args = p.parse_args(argv)
    if stale := stale_against_code():
        print("MODEL_STALE: the code changed under the model; update model/check.py (see SKILL.md)")
        print("\n".join(stale))
        return 2
    ok, n, cex = explore(
        broken=args.broken, scope=args.scope, one_runtime=args.one_runtime, known=args.assume_known_runtimes
    )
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
