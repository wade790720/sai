"""What the ledger file of an export (`archive.json`) says, also when it is damaged or from an older version."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = 1
_PATH_TEXT = re.compile(r'"path"\s*:\s*("(?:[^"\\]|\\.)*")')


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
        "last_error": "",
        "entries": {},
        "cleanup": [],
        "kept": [],
        "held": [],
        "import_again": [],
    }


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
        state["last_error"] += " 也看不出原本的匯出資料夾，請重新選擇。"
    return state


def keep_damaged(path: Path) -> str:
    try:
        copy = path.with_name(f"archive.damaged-{path.stat().st_mtime_ns}.json")
        if not copy.exists():
            shutil.copyfile(path, copy)
    except OSError:
        return "檔案庫紀錄無法讀取，匯出已停止，也沒能留下副本。請先備份 archive.json 再重新開啟匯出。"
    return f"檔案庫紀錄無法讀取，匯出已停止。損壞的紀錄另存為 {copy.name}；重新開啟匯出會從空的紀錄開始，不刪除也不覆蓋資料夾裡的檔案。"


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
