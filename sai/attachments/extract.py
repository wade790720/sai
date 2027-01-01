"""Attachment text extraction and source snapshots (RUNTIME-CHAT-003B).

Snapshots are keyed by (blob sha256, extractor version), never by attachment
id, so two attachments over one blob share one snapshot. Scope is checked on
the attachment before any snapshot is looked up. Snapshot text is untrusted.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sai.attachments.models import LIMITS, AttachmentLimits, now_iso
from sai.attachments.pdf_worker import MEMORY_LIMITED
from sai.attachments.store import replace_when_free

EXTRACTOR = "sai-003b.1"
WORKER = Path(__file__).with_name("pdf_worker.py")

READY = "READY"
NO_TEXT = "NO_TEXT"
FAILED = "FAILED"

DETERMINISTIC = frozenset({"PDF_ENCRYPTED", "PDF_INVALID", "PDF_TOO_MANY_PAGES", "SCANNED_NO_TEXT",
                           "ENCODING_UNSUPPORTED", "EMPTY_TEXT", "IMAGE_UNREADABLE"})

REASONS = {
    "SCANNED_NO_TEXT": "the PDF has no text layer (probably a scan or images); Sai cannot read images yet",
    "PDF_ENCRYPTED": "the PDF is password-protected",
    "PDF_INVALID": "the PDF is damaged or not a PDF Sai can parse",
    "PDF_TOO_MANY_PAGES": "the PDF has more pages than Sai reads",
    "PDF_TIMEOUT": "reading the PDF took too long and was stopped",
    "PDF_TOO_COMPLEX": "the PDF needed more memory than Sai allows",
    "WORKER_FAILED": "the PDF reader stopped unexpectedly",
    "EXTRACTOR_BUSY": "too many files were being read at once",
    "PARSER_UNAVAILABLE": "the PDF reader is not installed",
    "RENDERER_UNAVAILABLE": "the PDF page renderer (pypdfium2) is not installed",
    "ENCODING_UNSUPPORTED": "the text file is not UTF-8",
    "EMPTY_TEXT": "the file contains no text",
    "IMAGE_UNREADABLE": "the image could not be decoded",
    "VISION_PROVIDER_UNAVAILABLE": "no vision-capable model is configured and available, so the image was not read",
    "VISION_PROVIDER_REJECTED": "the vision model's provider refused the request (key, quota or billing)",
    "VISION_PROVIDER_ERROR": "the vision model failed",
    "VISION_TIMEOUT": "the vision model did not answer in time",
    "VISION_MALFORMED": "the vision model's answer could not be understood",
    "VISION_OUTPUT_TRUNCATED": "the vision model's answer stopped at its length limit, so the text is incomplete",
    "IMAGE_NOT_READ_YET": "images are not read in this setup",
    "VISION_CONSENT_REQUIRED": "the user did not approve sending this image to the vision provider, so it was not read",
    "VISION_ROUTE_CHANGED": "the vision provider changed since the user approved it, so the image was not sent",
}


@dataclass
class Snapshot:
    blob_sha: str
    version: str
    kind: str
    status: str
    method: str
    failure_code: str | None = None
    text: str = ""
    text_hash: str | None = None
    #: PDF only: [start, end) of each page in `text`, page n at index n-1.
    #: Physical page order in the file, not printed page labels.
    pages: list[list[int]] | None = None
    page_count: int | None = None
    empty_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    truncated: bool = False
    extracted_at: str = ""
    elapsed_ms: int = 0
    isolation: dict[str, Any] = field(default_factory=dict)
    #: RUNTIME-CHAT-003C, images only: `text` is the model's transcription of
    #: visible text (模型文字辨識) and `description` its interpretation
    #: (模型視覺解析). Both are MODEL_DERIVED and kept apart. `vision` records
    #: the route, egress host, every attempt and sanitized size, never image bytes.
    description: str = ""
    description_hash: str | None = None
    vision: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """Receipt / event view, no text."""
        return {"status": self.status, "failure_code": self.failure_code, "method": self.method,
                "chars": len(self.text), "page_count": self.page_count,
                "pages_read": len(self.pages) if self.pages is not None else None,
                "empty_pages": self.empty_pages[:50], "truncated": self.truncated,
                "extracted_at": self.extracted_at, "elapsed_ms": self.elapsed_ms,
                **({"vision": {k: self.vision.get(k) for k in ("provider", "model", "egress_host", "image_kind",
                                                              "ocr_state", "description_state", "attempts",
                                                              "sanitized")},
                    "description_chars": len(self.description)} if self.vision else {})}


def normalize(text: str) -> str:
    """Deterministic: NFC, LF line ends, no trailing spaces, at most one blank line."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


#: CJK Radicals Supplement forms with no NFKC mapping that PDF producers put
#: in place of ordinary ideographs (found live: Chrome's PDF of zh-TW text
#: gave ⻑ for 長, and Kangxi ⼀ ⽇ ⽉ ⾏ for 一 日 月 行).
_RADICALS = str.maketrans({
    "⺠": "民", "⻄": "西", "⻅": "见", "⻆": "角", "⻑": "長", "⻓": "长", "⻔": "门",
    "⻘": "青", "⻝": "食", "⻢": "马", "⻣": "骨", "⻤": "鬼", "⻥": "鱼", "⻦": "鸟",
    "⻨": "麦", "⻩": "黄", "⻬": "齐", "⻮": "齿", "⻰": "龙",
})
_RADICAL_RUN = re.compile("[⺀-⿟]")


def fold_radicals(text: str) -> str:
    return _RADICAL_RUN.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text.translate(_RADICALS))


def version_for(kind: str) -> str:
    if kind != "pdf":
        return f"{EXTRACTOR}+text"
    try:
        from importlib.metadata import version

        return f"{EXTRACTOR}+pypdf-{version('pypdf')}"
    except Exception:
        return f"{EXTRACTOR}+pypdf-missing"


def version_tag(version: str) -> str:
    return hashlib.sha256(version.encode()).hexdigest()[:12]


class SnapshotStore:
    def __init__(self, root_fn) -> None:
        self._root_fn = root_fn
        self._mem: dict[tuple[str, str], Snapshot] = {}
        self._lock = threading.Lock()

    def _path(self, sha: str, version: str) -> Path:
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("not a sha256 hex digest")
        return Path(self._root_fn()) / "snapshots" / sha[:2] / f"{sha}.{version_tag(version)}.json"

    def get(self, sha: str, version: str) -> Snapshot | None:
        path = self._path(sha, version)
        with self._lock:
            hit = self._mem.get((sha, version))
        if hit is not None and path.is_file():
            return hit
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            snap = Snapshot(**data)
        except (OSError, ValueError, TypeError):
            return None
        if snap.version != version or snap.blob_sha != sha:
            return None
        if snap.text_hash and hashlib.sha256(snap.text.encode("utf-8")).hexdigest() != snap.text_hash:
            return None
        if snap.description_hash and hashlib.sha256(snap.description.encode("utf-8")).hexdigest() != snap.description_hash:
            return None
        self._remember(snap)
        return snap

    def put(self, snap: Snapshot) -> None:
        self._remember(snap)
        path = self._path(snap.blob_sha, snap.version)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.part")
        tmp.write_text(json.dumps(asdict(snap), ensure_ascii=False), encoding="utf-8")
        replace_when_free(tmp, path)

    def _remember(self, snap: Snapshot) -> None:
        with self._lock:
            self._mem[(snap.blob_sha, snap.version)] = snap
            while len(self._mem) > 64:
                self._mem.pop(next(iter(self._mem)))


def _finish(snap: Snapshot, started: float) -> Snapshot:
    snap.elapsed_ms = int((time.monotonic() - started) * 1000)
    snap.extracted_at = now_iso()
    if snap.text:
        snap.text_hash = hashlib.sha256(snap.text.encode("utf-8")).hexdigest()
    if snap.description:
        snap.description_hash = hashlib.sha256(snap.description.encode("utf-8")).hexdigest()
    return snap


def extract_text_file(blob: Path, sha: str, kind: str, limits: AttachmentLimits = LIMITS) -> Snapshot:
    """TXT / Markdown. Encoding policy: UTF-8 only (a BOM is allowed). The
    003A upload already refuses anything else; checked again here."""
    started = time.monotonic()
    snap = Snapshot(blob_sha=sha, version=version_for(kind), kind=kind, status=FAILED,
                    method="utf-8" if kind == "txt" else "utf-8 markdown")
    try:
        text = blob.read_bytes()[: limits.text_bytes + 3].decode("utf-8-sig")
    except UnicodeDecodeError:
        snap.failure_code = "ENCODING_UNSUPPORTED"
        return _finish(snap, started)
    text = normalize(text)
    if len(text) > limits.extract_max_chars:
        text, snap.truncated = text[: limits.extract_max_chars], True
    if not text:
        snap.failure_code = "EMPTY_TEXT"
        return _finish(snap, started)
    snap.status, snap.text = READY, text
    return _finish(snap, started)


def _windows_job(name: str, memory: int):
    """The Job Object that the worker enters by itself before it opens the PDF."""
    try:
        import win32job

        job = win32job.CreateJobObject(None, name)
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["ProcessMemoryLimit"] = memory
        info["BasicLimitInformation"]["LimitFlags"] = (
            win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | win32job.JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        )
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        return job
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "PDF not read: no Job Object can cap the memory of its worker (%s)", type(exc).__name__
        )
        return None


def run_pdf_worker(
    blob: Path | bytes, limits: AttachmentLimits = LIMITS, render: tuple[Path, int] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(worker result, what isolation was enforced). One child per document,
    killed on timeout; never raises. Bytes go to it by stdin and are never a file.
    `render` (folder, long side px) renders the pages to PNG instead."""
    posix = os.name != "nt"
    data = blob if isinstance(blob, bytes) else None
    owner = str(os.getpid()) if posix else f"sai-pdf-{secrets.token_hex(16)}"
    cmd = [
        sys.executable,
        "-I",
        str(WORKER),
        "-" if data is not None else str(blob),
        str(limits.pdf_max_pages),
        str(limits.extract_max_chars),
        str(limits.pdf_worker_memory_bytes),
        owner,
    ]
    timeout = limits.pdf_timeout_s
    if render is not None:
        cmd += [str(render[0]), str(render[1])]
        timeout = limits.pdf_render_timeout_s
    isolation = {"process": True, "timeout_s": timeout, "memory_limit": False}
    job = None if posix else _windows_job(owner, limits.pdf_worker_memory_bytes)
    if not posix and job is None:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            # On Linux the thread that watches Sai would else take 64 to 128 MiB of the memory cap for its own heap.
            env={**os.environ, "MALLOC_ARENA_MAX": "1"},
            creationflags=0 if posix else subprocess.CREATE_NO_WINDOW,
        )
    except OSError:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    timed_out = False
    try:
        out, _ = proc.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        out, _ = proc.communicate()
    finally:
        if job is not None:
            try:
                import win32job

                info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
                isolation["peak_memory_bytes"] = int(info["PeakProcessMemoryUsed"])
            except Exception as exc:
                logging.getLogger(__name__).warning("PDF worker peak memory not read (%s)", type(exc).__name__)
            job.Close()  # KILL_ON_JOB_CLOSE terminates the worker when this handle closes
    first, _, out = out.partition(b"\n")
    isolation["memory_limit"] = first == MEMORY_LIMITED
    if timed_out:
        return {"ok": False, "code": "PDF_TIMEOUT"}, isolation
    if not isolation["memory_limit"]:
        logging.getLogger(__name__).warning("PDF worker ended without a memory cap (exit code %s)", proc.returncode)
    if proc.returncode != 0 or not isolation["memory_limit"]:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    try:
        result = json.loads(out)
    except ValueError:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    return (result if isinstance(result, dict) else {"ok": False, "code": "WORKER_FAILED"}), isolation


def extract_pdf(
    blob: Path, sha: str, limits: AttachmentLimits = LIMITS, slots: threading.Semaphore | None = None
) -> Snapshot:
    started = time.monotonic()
    snap = Snapshot(blob_sha=sha, version=version_for("pdf"), kind="pdf", status=FAILED,
                    method=version_for("pdf").split("+", 1)[1])
    if slots is not None and not slots.acquire(timeout=limits.pdf_timeout_s):
        snap.failure_code = "EXTRACTOR_BUSY"
        return _finish(snap, started)
    try:
        result, snap.isolation = run_pdf_worker(blob, limits)
    finally:
        if slots is not None:
            slots.release()
    if not result.get("ok"):
        snap.failure_code = str(result.get("code") or "WORKER_FAILED")
        snap.page_count = result.get("page_count")
        return _finish(snap, started)
    pages = [normalize(fold_radicals(str(p))) for p in result.get("pages") or []]
    snap.page_count = int(result.get("page_count") or len(pages))
    snap.failed_pages = [int(n) for n in result.get("failed_pages") or []]
    snap.truncated = bool(result.get("truncated"))
    snap.empty_pages = [n for n, p in enumerate(pages, 1) if not p]
    if sum(len(re.sub(r"\s", "", p)) for p in pages) < 4 * max(1, len(pages)):
        snap.status, snap.failure_code = NO_TEXT, "SCANNED_NO_TEXT"
        return _finish(snap, started)
    parts: list[str] = []
    bounds: list[list[int]] = []
    offset = 0
    for p in pages:
        if parts:
            offset += 2
        bounds.append([offset, offset + len(p)])
        parts.append(p)
        offset += len(p)
    snap.status, snap.text, snap.pages = READY, "\n\n".join(parts), bounds
    return _finish(snap, started)


__all__ = ["DETERMINISTIC", "FAILED", "NO_TEXT", "READY", "REASONS", "Snapshot", "SnapshotStore",
           "extract_pdf", "extract_text_file", "normalize", "run_pdf_worker", "version_for"]
