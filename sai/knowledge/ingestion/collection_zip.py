"""A zip dropped into a collection becomes the files inside it."""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sai.knowledge.ingestion.collection_paths import clean_path

_SKIP_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
#: Feeds one file's bytes to the sink it is given and returns how many there were.
Stream = Callable[[Callable[[bytes], None]], int]


def expand_zip(blob: Path, base: str, store: Callable[[Stream, int], tuple[str, int]]) -> dict[str, dict[str, Any]]:
    """The files of a zip under `base`, each kept through `store`, or left out with a reason."""
    # collection imports this module, so its names are read at the call.
    from sai.knowledge.ingestion.collection import (
        DOC_TYPES,
        FILE_BYTES,
        IMAGE_EXT,
        MAX_FILES,
        ZIP_EXPANDED_BYTES,
        CollectionError,
    )

    try:
        archive = zipfile.ZipFile(blob)
    except (zipfile.BadZipFile, OSError):
        raise CollectionError(400, "archive_invalid", "the zip file is damaged") from None
    out: dict[str, dict[str, Any]] = {}
    total = 0
    with archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) > MAX_FILES:
            raise CollectionError(413, "collection_too_many_files", f"a collection holds at most {MAX_FILES} files")
        for member in members:
            name = member.filename
            if not member.flag_bits & 0x800:  # no UTF-8 flag: zipfile decoded cp437
                try:
                    name = name.encode("cp437").decode("utf-8")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            if name.startswith("__MACOSX/") or posixpath.basename(name).lower() in _SKIP_NAMES:
                continue
            try:
                path = clean_path(posixpath.join(base, name) if base else name)
            except CollectionError:
                continue
            ext = posixpath.splitext(path)[1].lower()
            if ext not in DOC_TYPES and ext not in IMAGE_EXT:
                out[path] = {"sha": None, "size": member.file_size, "reason": "type_unsupported"}
                continue
            if member.file_size > FILE_BYTES:
                out[path] = {"sha": None, "size": member.file_size, "reason": "file_too_large"}
                continue
            total += member.file_size
            if total > ZIP_EXPANDED_BYTES:
                raise CollectionError(413, "archive_too_large", "the zip expands to more than Sai accepts")

            def stream(sink: Callable[[bytes], None], member: zipfile.ZipInfo = member) -> int:
                n = 0
                with archive.open(member) as fh:
                    while chunk := fh.read(256 * 1024):
                        n += len(chunk)
                        sink(chunk)
                return n

            try:
                sha, size = store(stream, FILE_BYTES)
                out[path] = {"sha": sha, "size": size}
            except CollectionError as exc:
                out[path] = {"sha": None, "size": member.file_size, "reason": exc.code}
            except (zipfile.BadZipFile, OSError, EOFError, RuntimeError):
                out[path] = {"sha": None, "size": member.file_size, "reason": "archive_member_unreadable"}
    return out
