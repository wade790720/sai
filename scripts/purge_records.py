"""Remove named records from Sai's append-only stores.

DATA-HYGIENE-001. Verification and smoke testing leave records behind in the
owner's real data. Outcomes pointing at runs that never happened, the CASEs
and Pattern candidates derived from them, and throwaway conversations. The
canonical stores are append-only with no delete path, so this is the one tool
that removes anything.

It takes an explicit list of ids and removes exactly those, with no pattern
matching, no date range and no "looks like a test" heuristic. An id not in
the list is not touched, and an id in the list that does not exist is
reported.

Each file is copied to <name>.<date-time>.purge-backup before it is rewritten.
A run never overwrites the backup of an earlier run. The rewrite goes through
a .tmp + rename so an interruption cannot leave a half-written store. Every
store is checked before the first one is rewritten, so a plan or a record that
stops the run stops it with no store changed. When a rewrite fails (disk full, a
store in use, Ctrl-C), the stores already changed are put back from their
backups. If that fails too, the run names each changed store and its backup. The same
command can then run again and ends like one good run.

Usage:
    python scripts/purge_records.py --plan plan.json            # dry run
    python scripts/purge_records.py --plan plan.json --confirm  # apply
Add --allow-real-root to apply it to the person's real Sai data.

The plan is {"outcomes": [...], "memory": [...], "threads": [...]}; removing a
thread also removes its messages, since a message whose thread is gone is
unreachable by every read path, and the annotation rows of those messages
(RUNTIME-ANSWER-THEN-RELATE-001: message_annotations.jsonl, matched by message
id and workspace, so a row of another workspace is never touched).

Stop the runtime first. These stores keep their rows in memory, so a running
process would still serve the removed records until it restarts.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import signal
import sys
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sai.attachments.store import replace_when_free
from sai.backup import require_runtime_stopped
from sai.paths import get_sai_root
from scripts.cleanup_test_data import Refused, guard_write_root

TARGETS: dict[str, tuple[str, Callable[[dict[str, Any]], str | None]]] = {
    "outcomes": ("data/outcomes/outcomes.jsonl", lambda r: r.get("id")),
    "memory": ("data/memory/records/records.jsonl", lambda r: r.get("id")),
    "threads": ("data/conversations/threads.jsonl", lambda r: r.get("id")),
    "messages": ("data/conversations/messages.jsonl", lambda r: r.get("thread_id")),
    "message_annotations": ("data/conversations/message_annotations.jsonl",
                            lambda r: (r.get("message_id"), r.get("workspace_id"))),
}
DERIVED = frozenset({"messages", "message_annotations"})


def read_rows(path: Path) -> list[tuple[str, dict[str, Any] | None]]:
    out: list[tuple[str, dict[str, Any] | None]] = []
    if not path.exists():
        return out
    for line in open(path, encoding="utf-8"):
        stripped = line.rstrip("\n")
        if not stripped.strip():
            continue
        try:
            out.append((stripped, json.loads(stripped)))
        except Exception:
            out.append((stripped, None))
    return out


@contextlib.contextmanager
def _stops_noted(writes: bool) -> Iterator[list[str]]:
    """While a run writes, Ctrl-C and a stop signal are noted here and not raised, so none lands between a rename and
    the note that it was done. `_rewrite` looks before each store."""
    stops: list[str] = []
    before: dict[int, Any] = {}
    try:
        for name in ("SIGINT", "SIGTERM", "SIGBREAK") if writes else ():
            if number := getattr(signal, name, None):  # SIGBREAK is Windows only
                before[number] = signal.signal(number, lambda got, _frame: stops.append(signal.Signals(got).name))
        yield stops
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _tmp(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".tmp")


def _back_up(path: Path) -> Path:
    while True:  # the Windows clock can give two runs the same microsecond
        backup = path.with_name(f"{path.name}.{datetime.now():%Y%m%d-%H%M%S-%f}.purge-backup")
        if not backup.exists():
            break
    _tmp(path).write_bytes(path.read_bytes())
    replace_when_free(_tmp(path), backup)  # renamed once it is whole, so no backup is ever cut short
    return backup


def _put_back(path: Path, backup: Path) -> bool:
    try:
        _tmp(path).write_bytes(backup.read_bytes())
        replace_when_free(_tmp(path), path)
    except OSError:
        return False
    return True


def _rewrite(rewrites: list[tuple[Path, list[str]]], stops: Sequence[str]) -> None:
    """Every store or none. The new files are all written before the first store changes, because that is where a
    full disk stops."""
    backups: dict[Path, Path] = {}
    changed: list[Path] = []
    try:
        for path, keep in rewrites:
            backups[path] = _back_up(path)
            _tmp(path).write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
        for path in backups:
            if stops:
                raise InterruptedError(stops[0])
            replace_when_free(_tmp(path), path)
            changed.append(path)
    except OSError as exc:
        # The last one first: what stays changed is what the next run finds.
        while changed and _put_back(changed[-1], backups[changed[-1]]):
            changed.pop()
        for path, _keep in rewrites:
            with contextlib.suppress(OSError):
                _tmp(path).unlink()
        why = f"The purge stopped: {type(exc).__name__} {exc}\n"
        if not changed:
            raise Refused(why + "No store was changed. Run the same command again.") from exc
        raise Refused(
            why
            + "Changed, and not put back. To undo, copy the backup over the store:\n"
            + "".join(f"  {path}\n    backup: {backups[path]}\n" for path in changed)
            + "Not changed:\n"
            + "".join(f"  {path}\n" for path, _keep in rewrites if path not in changed)
            + "To finish the purge instead, run the same command again."
        ) from exc


def purge(root: Path, plan: dict[str, list[str]], *, apply: bool, stops: Sequence[str] = ()) -> int:
    plan = dict(plan)
    plan["messages"] = list(plan.get("threads") or [])
    threads = set(plan["messages"])
    plan["message_annotations"] = [
        (obj.get("id"), obj.get("workspace_id"))
        for _raw, obj in read_rows(root / TARGETS["messages"][0]) if obj and obj.get("thread_id") in threads]

    total_removed = 0
    problems: list[str] = []
    rewrites: list[tuple[Path, list[str]]] = []

    for key, ids in plan.items():
        wanted = set(ids or [])
        if not wanted:
            continue
        rel, id_of = TARGETS[key]
        path = root / rel
        rows = read_rows(path)
        if not rows:
            if key != "message_annotations":
                problems.append(f"{key}: {rel} is missing or empty")
            continue

        keep = [raw for raw, obj in rows if not (obj and id_of(obj) in wanted)]
        removed = len(rows) - len(keep)
        seen = {id_of(obj) for _raw, obj in rows if obj and id_of(obj) in wanted}
        try:
            missing = sorted(wanted - seen)
        except TypeError:
            odd = [
                m for m in wanted - seen if not all(isinstance(v, str) for v in (m if isinstance(m, tuple) else (m,)))
            ]
            shape = " (message id, workspace_id)" if key == "message_annotations" else ""
            raise Refused(
                f"{key}: ids with an empty or non-text part are mixed with complete ones. "
                f"No store was changed. The ids{shape}: {sorted(odd, key=repr)}"
            ) from None
        if missing and key not in DERIVED:
            problems.append(f"{key}: {len(missing)} id(s) not found — {missing[:4]}")

        unparsable = sum(1 for _raw, obj in rows if obj is None)
        note = f"  ({unparsable} unparsable line(s) preserved)" if unparsable else ""
        print(f"  {key:19} {len(rows):5} rows -> {len(keep):5}   removing {removed}{note}")
        total_removed += removed

        if removed:
            rewrites.append((path, keep))

    if problems:
        print("\nNOTES:")
        for p in problems:
            print(f"  - {p}")

    if apply:
        # Annotations are found through the messages, so they go first: a run that is killed between two stores
        # leaves the next one everything it needs.
        _rewrite(rewrites[::-1], stops)
    return total_removed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True, help="JSON file of explicit ids to remove")
    ap.add_argument("--confirm", action="store_true", help="actually rewrite the stores")
    ap.add_argument("--root", default=None, help="Sai root (defaults to the configured one)")
    ap.add_argument("--allow-real-root", action="store_true", help="let --confirm write the person's real Sai data")
    ap.add_argument("--port", type=int, default=8787,
                    help="port of the Sai that owns this data; writing stops while it listens")
    args = ap.parse_args(argv)

    root = Path(args.root) if args.root else get_sai_root()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    for key in plan:
        if key not in TARGETS or key in DERIVED:
            print(f"unknown store in plan: {key}")
            return 2

    if args.confirm:
        guard_write_root(root, args.allow_real_root)
        require_runtime_stopped(args.port)
    with _stops_noted(args.confirm) as stops:
        print(f"root: {root}")
        print(f"mode: {'APPLY' if args.confirm else 'DRY RUN'}\n")
        try:
            removed = purge(root, plan, apply=args.confirm, stops=stops)
        except Refused as exc:
            print(exc, file=sys.stderr, flush=True)
            return 1
        # Flushed before the handlers go back: the default action of a stop signal ends the process at once.
        print(f"\n{'removed' if args.confirm else 'would remove'} {removed} row(s)", flush=True)
    if not args.confirm:
        print("re-run with --confirm to apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
