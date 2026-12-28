"""Blob and registry storage for attachments (RUNTIME-CHAT-003A).

    data/attachments/            (gitignored)
      temp/<random>.part         in-flight uploads, server-named
      blobs/<ab>/<sha256>        immutable, content-addressed bytes
      registry/attachments.jsonl append-only; last row per id wins

No filename ever reaches a path: blob paths are built from a hex digest,
temp paths from a random token, and every resolved path is checked to stay
inside the root. Finalize is os.replace (atomic on one volume).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

from sai.attachments.models import AttachmentRecord
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe


def replace_when_free(tmp: Path, path: Path) -> None:
    """os.replace, or remove `tmp` and raise. On Windows the rename is refused while another
    process (a virus scanner, an indexer) has the file open. That lasts milliseconds, so wait
    and try again before giving up."""
    for wait in (0.02, 0.05, 0.1, 0.2, 0.4, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if wait is None:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(wait)


def _damaged(blob: Path) -> bool:
    try:
        return hashlib.sha256(blob.read_bytes()).hexdigest() != blob.name
    except OSError:
        return False  # held by another program: nobody can tell


class AttachmentStore:
    def __init__(self, *, persist: bool = False, root: Path | None = None) -> None:
        self.persist = persist
        self._root = Path(root) if root else None
        self._lock = threading.RLock()
        self.records: dict[str, AttachmentRecord] = {}
        if self._root is not None or persist:
            self._load()

    @property
    def root(self) -> Path:
        if self._root is None:
            if self.persist:
                from sai.paths import get_data_dir

                self._root = get_data_dir() / "attachments"
            else:
                self._root = Path(tempfile.mkdtemp(prefix="sai-attachments-"))
        return self._root

    def _inside(self, path: Path) -> Path:
        # Lexical, not resolve(): every component below the root is server-made
        # hex, and resolve() races a concurrent os.replace on Windows.
        root = os.path.normcase(os.path.abspath(self.root))
        resolved = os.path.normcase(os.path.abspath(path))
        if os.path.commonpath([root, resolved]) != root:
            raise ValueError("attachment path escaped its root")
        return path

    def blob_path(self, sha256: str) -> Path:
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError("not a sha256 hex digest")
        return self._inside(self.root / "blobs" / sha256[:2] / sha256)

    def open_temp(self) -> tuple[Path, BinaryIO]:
        folder = self.root / "temp"
        folder.mkdir(parents=True, exist_ok=True)
        path = self._inside(folder / f"{secrets.token_hex(16)}.part")
        return path, open(path, "xb")

    def finalize(self, temp: Path, sha256: str) -> bool:
        """Move a verified temp file to its content address. Returns True if
        new bytes were stored, False if identical bytes already existed. A stored
        file that a power cut or a disk fault damaged is replaced."""
        target = self.blob_path(sha256)
        with self._lock:
            if target.exists() and not _damaged(target):
                temp.unlink(missing_ok=True)
                return False
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_when_free(temp, target)
            return True

    def discard_temp(self, temp: Path | None) -> None:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    def sweep_temp(self, older_than_s: float) -> int:
        folder = self.root / "temp"
        if not folder.is_dir():
            return 0
        cutoff = time.time() - older_than_s
        n = 0
        for p in folder.glob("*.part"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    n += 1
            except OSError:
                continue
        return n

    def delete_blob(self, sha256: str) -> None:
        try:
            self.blob_path(sha256).unlink(missing_ok=True)
        except OSError:
            pass

    def blob_hashes(self) -> Iterable[str]:
        folder = self.root / "blobs"
        if not folder.is_dir():
            return []
        return [p.name for p in folder.glob("*/*") if p.is_file()]

    def blob_size(self, sha256: str) -> int:
        try:
            return self.blob_path(sha256).stat().st_size
        except OSError:
            return 0

    def _registry(self) -> Path:
        return self.root / "registry" / "attachments.jsonl"

    def _load(self) -> None:
        # TRACK-A A6: per-line decode, a torn multibyte tail (crash mid-append)
        # skips that line only, never raises UnicodeDecodeError for the file.
        rows, self.load_stats = read_jsonl_safe(self._registry())
        for row in rows:
            try:
                rec = AttachmentRecord.from_row(row)
            except (ValueError, TypeError):
                continue
            self.records[rec.attachment_id] = rec

    def compact(self, max_bytes: int = 2_000_000) -> None:
        with self._lock:
            path = self._registry()
            if not path.is_file() or path.stat().st_size <= max_bytes:
                return
            tmp = path.with_suffix(".compact")
            tmp.write_text("".join(json.dumps(r.to_row(), ensure_ascii=False) + "\n"
                                   for r in self.records.values()), encoding="utf-8", newline="\n")
            os.replace(tmp, path)

    def save(self, rec: AttachmentRecord) -> None:
        with self._lock:
            self.records[rec.attachment_id] = rec
            if not self.persist and self._root is None:
                return
            path = self._registry()
            path.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(path, json.dumps(rec.to_row(), ensure_ascii=False))


__all__ = ["AttachmentStore", "replace_when_free"]
