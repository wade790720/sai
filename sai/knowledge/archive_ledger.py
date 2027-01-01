"""What the ledger file of an export (`archive.json`) says, also when it is damaged or from an older version."""

from __future__ import annotations

import errno
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = 1
_PATH_TEXT = re.compile(r'"path"\s*:\s*("(?:[^"\\]|\\.)*")')


def disk_error(exc: OSError, file: str) -> dict[str, Any]:
    """Without the text of the system, which is in the language of Windows and not in that of the screen."""
    code = {errno.ENOSPC: "full", errno.EDQUOT: "full", errno.EACCES: "denied", errno.EPERM: "denied"}
    name = errno.errorcode.get(exc.errno or 0, type(exc).__name__)
    return {"code": code.get(exc.errno or 0, "disk"), "file": file, "detail": name}


def _error_of(raw: Any) -> dict[str, Any] | None:
    """A ledger from before SAI-801 has a sentence here, and it stands in Chinese on every screen."""
    if isinstance(raw, dict) and isinstance(raw.get("code"), str):
        return dict(raw)
    return {"code": "old"} if raw else None


def clean_root(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("path")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("path")
    return str(path)


def fresh_ledger() -> dict[str, Any]:
    return {
        "v": VERSION,
        "enabled": False,
        "path": "",
        "needs_path": False,
        #: The path changed and no sync has seen the new folder yet, so the rows can still be of the old one.
        "moved": False,
        #: Why the last sync left something out: a code and its values. The screen has the words.
        "last_error": None,
        "entries": {},
        "cleanup": [],
        #: The folders that this sync makes in `path`, each level of its own, until it ends. After a crash the next
        #: one takes the empty ones away.
        "making": [],
        "kept": [],
        "held": [],
        "import_again": [],
    }


def leave_folder(state: dict[str, Any], root: Path) -> None:
    """The export goes to `root` from now on. Only the copies that are there, as in a folder the person moved, are still
    Sai's: a row or a folder name from the old place would take an empty folder of the person here. Call it when `root`
    is there. Before that every row looks gone, and a copy whose document left meanwhile would stay for good."""
    if not state["moved"]:
        return
    state["moved"] = False
    state["making"] = []
    state["cleanup"] = [row for row in state["cleanup"] if (root / row["rel"]).is_file()]
    state["entries"] = {sid: row for sid, row in state["entries"].items() if (root / row["rel"]).is_file()}


def damaged_ledger(path: Path, text: str) -> dict[str, Any]:
    state = fresh_ledger()
    state["last_error"] = keep_damaged(path)
    found = _PATH_TEXT.search(text)
    try:
        state["path"] = clean_root(json.loads(found.group(1))) if found else ""
    except (ValueError, TypeError):
        found = None
    if found is None:
        state["needs_path"] = True
    return state


def stored_ledger(raw: dict[str, Any]) -> dict[str, Any]:
    state = fresh_ledger()
    state.update({key: raw[key] for key in ("enabled", "path", "held") if key in raw})
    state["last_error"] = _error_of(raw.get("last_error"))
    state["needs_path"] = bool(raw.get("needs_path"))
    state["moved"] = bool(raw.get("moved"))
    state["entries"] = ledger_entries(raw.get("entries"))
    state["cleanup"] = [row for row in (ledger_row(item) for item in raw.get("cleanup") or []) if row]
    for key in ("kept", "import_again", "making"):
        state[key] = [item for item in raw.get(key) or [] if isinstance(item, str) and item]
    return state


def keep_damaged(path: Path) -> dict[str, Any]:
    try:
        copy = path.with_name(f"archive.damaged-{path.stat().st_mtime_ns}.json")
        if not copy.exists():
            shutil.copyfile(path, copy)
    except OSError:
        return {"code": "ledger_not_kept"}
    return {"code": "ledger", "file": copy.name}


def ledger_row(raw: Any) -> dict[str, Any] | None:
    if not (isinstance(raw, dict) and raw.get("rel") and raw.get("sha256")):
        return None
    row: dict[str, Any] = {"rel": str(raw["rel"]), "sha256": str(raw["sha256"])}
    stat = raw.get("stat")
    if (
        isinstance(raw.get("src"), str)
        and isinstance(stat, list)
        and len(stat) == 3
        and all(type(n) is int for n in stat)
    ):
        row["src"], row["stat"] = raw["src"], list(stat)
    return row


def ledger_entries(raw: Any) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    if not isinstance(raw, dict):
        return found
    for source_id, item in raw.items():
        row = ledger_row(item)
        if isinstance(source_id, str) and row:
            found[source_id] = row
    return found
