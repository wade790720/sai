#!/usr/bin/env python3
"""Back up, verify and restore the Workspace data folder (<SAI_ROOT>/data).

  python scripts/backup_data.py create [--dest DIR] [--keep 14]
  python scripts/backup_data.py list [--dest DIR]
  python scripts/backup_data.py verify ARCHIVE
  python scripts/backup_data.py restore ARCHIVE --to NEW_DIR
  python scripts/backup_data.py restore ARCHIVE --replace-live      # every Sai on this data stopped; current data is moved aside
  python scripts/backup_data.py check                               # JSONL lines that are not JSON, torn tails

Backups go to SAI_BACKUP_DIR, else ~/SaiBackups (outside the repository).
Schedule `create` daily with Windows Task Scheduler; see
docs/handbook/reference/developer/data-safety.md.
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sai.backup import (
    DEFAULT_KEEP,
    BackupError,
    check_data,
    create_backup,
    default_backup_dir,
    list_backups,
    read_manifest,
    restore_backup,
    verify_backup,
)
from sai.paths import get_data_dir


def main(argv=None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create")
    p.add_argument("--dest", type=Path)
    p.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    p.add_argument("--port", type=int, default=8787, help="port of the Sai that owns this data")
    p = sub.add_parser("list")
    p.add_argument("--dest", type=Path)
    p = sub.add_parser("verify")
    p.add_argument("archive", type=Path)
    p = sub.add_parser("restore")
    p.add_argument("archive", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--to", type=Path)
    g.add_argument("--replace-live", action="store_true")
    p.add_argument("--port", type=int, default=8787, help="--replace-live also stops while a Sai answers on this port")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    data_dir = get_data_dir()
    try:
        if args.cmd == "create":
            r = create_backup(data_dir, args.dest, keep=args.keep, ports=[args.port])
            print(f"backup: {r.path} ({r.files} files, {r.bytes:,} bytes)")
            if r.runtime_running:
                print(f"note: a runtime was answering on {r.runtime_running}; JSONL tails in progress were left out")
            for name in r.trimmed:
                print(f"  left out a write in progress at the end of {name}")
            for name in r.unsettled:
                print(f"  WARNING: {name} kept changing or did not parse; copied as last read")
            for old in r.pruned:
                print(f"  removed old backup {old.name}")
            return 0
        if args.cmd == "list":
            for path in list_backups(args.dest):
                m = read_manifest(path)
                print(f"{path.name}  {m.get('created_at')}  {len(m.get('files', []))} files  {m.get('total_bytes', 0):,} bytes")
            print(f"({args.dest or default_backup_dir()})")
            return 0
        if args.cmd == "verify":
            problems = verify_backup(args.archive)
            print("verify: OK" if not problems else "verify: FAIL\n  " + "\n  ".join(problems))
            return 1 if problems else 0
        if args.cmd == "restore":
            target = restore_backup(
                args.archive, to=args.to, data_dir=data_dir, replace_live=args.replace_live, ports=[args.port]
            )
            print(f"restored into {target}")
            return 0
        if args.cmd == "check":
            bad = 0
            for row in check_data(data_dir):
                if row["not_json"] or row["torn_tail_bytes"]:
                    bad += 1
                    print(f"{row['path']}: {row['not_json']} lines not JSON, torn tail {row['torn_tail_bytes']} bytes")
            print("check: no damaged JSONL lines" if not bad else f"check: {bad} files need a look (nothing was changed)")
            return 0
    except BackupError as exc:
        print(f"error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
