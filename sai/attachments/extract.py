"""Attachment text extraction and source snapshots (RUNTIME-CHAT-003B).

    raw blob (003A, immutable bytes)
      -> extraction (TXT/MD in process; PDF in an isolated child process)
      -> Snapshot: normalized text + real page boundaries + method/version
         cached by (blob sha256, extractor version) — never by attachment id,
         so two attachments over one blob share one snapshot, while scope is
         still checked on the attachment before any snapshot is looked up.

Extracted != verified. A snapshot is what the bytes said, nothing more; its
text is untrusted user-supplied material wherever it goes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from sai.attachments.models import LIMITS, AttachmentLimits, now_iso

EXTRACTOR = "sai-003b.1"
WORKER = Path(__file__).with_name("pdf_worker.py")

READY = "READY"  # text extracted
NO_TEXT = "NO_TEXT"  # parsed, but no text layer (a scan) — never "read"
FAILED = "FAILED"

#: Outcomes that the same bytes would reproduce: cached. Anything else
#: (timeout, busy, worker crash) is retried on the next use.
DETERMINISTIC = frozenset({"PDF_ENCRYPTED", "PDF_INVALID", "PDF_TOO_MANY_PAGES", "SCANNED_NO_TEXT",
                           "ENCODING_UNSUPPORTED", "EMPTY_TEXT", "IMAGE_UNREADABLE"})

#: Plain-language reasons (prompt, receipt). Never contain file content.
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
    "ENCODING_UNSUPPORTED": "the text file is not UTF-8",
    "EMPTY_TEXT": "the file contains no text",
    # RUNTIME-CHAT-003C
    "IMAGE_UNREADABLE": "the image could not be decoded",
    "VISION_PROVIDER_UNAVAILABLE": "no vision-capable model is configured and available, so the image was not read",
    "VISION_PROVIDER_REJECTED": "the vision model's provider refused the request (key, quota or billing)",
    "VISION_PROVIDER_ERROR": "the vision model failed",
    "VISION_TIMEOUT": "the vision model did not answer in time",
    "VISION_MALFORMED": "the vision model's answer could not be understood",
    "IMAGE_NOT_READ_YET": "images are not read in this setup",
    # RUNTIME-CHAT-003D: the image was not sent anywhere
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
    failure_code: Optional[str] = None
    text: str = ""
    text_hash: Optional[str] = None
    #: PDF only: [start, end) of each page in `text`, page n at index n-1.
    #: Physical page order in the file, not printed page labels.
    pages: Optional[list[list[int]]] = None
    page_count: Optional[int] = None
    empty_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    truncated: bool = False
    extracted_at: str = ""
    elapsed_ms: int = 0
    #: What the isolation actually enforced (honest on every platform).
    isolation: dict[str, Any] = field(default_factory=dict)
    #: RUNTIME-CHAT-003C, images only: `text` is the model's transcription of
    #: visible text (模型文字辨識); `description` its interpretation (模型視覺解析).
    #: Both MODEL_DERIVED, kept apart; `vision` records route, egress host,
    #: every attempt, sanitized size — never image bytes.
    description: str = ""
    description_hash: Optional[str] = None
    vision: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """Receipt / event view — no text."""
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
    """PDF text only: radical code points back to the ideographs they stand
    for (Kangxi via NFKC, the rest by table). Text files are left as typed."""
    return _RADICAL_RUN.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text.translate(_RADICALS))


def version_for(kind: str) -> str:
    if kind != "pdf":
        return f"{EXTRACTOR}+text"
    try:
        from importlib.metadata import version

        return f"{EXTRACTOR}+pypdf-{version('pypdf')}"
    except Exception:  # noqa: BLE001
        return f"{EXTRACTOR}+pypdf-missing"


# -- store ---------------------------------------------------------------------------------


def version_tag(version: str) -> str:
    """The snapshot file's version component: <sha256>.<tag>.json."""
    return hashlib.sha256(version.encode()).hexdigest()[:12]


class SnapshotStore:
    """data/attachments/snapshots/<ab>/<sha256>.<version tag>.json, written
    atomically; a small in-memory front."""

    def __init__(self, root_fn) -> None:
        self._root_fn = root_fn  # the attachment store's lazily created root
        self._mem: dict[tuple[str, str], Snapshot] = {}
        self._lock = threading.Lock()

    def _path(self, sha: str, version: str) -> Path:
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("not a sha256 hex digest")
        return Path(self._root_fn()) / "snapshots" / sha[:2] / f"{sha}.{version_tag(version)}.json"

    def get(self, sha: str, version: str) -> Optional[Snapshot]:
        key = (sha, version)
        with self._lock:
            hit = self._mem.get(key)
        if hit is not None:
            return hit
        path = self._path(sha, version)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            snap = Snapshot(**data)
        except (OSError, ValueError, TypeError):
            return None
        if snap.version != version or snap.blob_sha != sha:
            return None
        if snap.text_hash and hashlib.sha256(snap.text.encode("utf-8")).hexdigest() != snap.text_hash:
            return None  # immutable or nothing: a changed file is not the snapshot
        if snap.description_hash and hashlib.sha256(snap.description.encode("utf-8")).hexdigest() != snap.description_hash:
            return None  # RUNTIME-CHAT-003E: the same holds for an image's description
        self._remember(snap)
        return snap

    def put(self, snap: Snapshot) -> None:
        self._remember(snap)
        path = self._path(snap.blob_sha, snap.version)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.part")
        tmp.write_text(json.dumps(asdict(snap), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def _remember(self, snap: Snapshot) -> None:
        with self._lock:
            self._mem[(snap.blob_sha, snap.version)] = snap
            while len(self._mem) > 64:
                self._mem.pop(next(iter(self._mem)))


# -- extraction -------------------------------------------------------------------------------


def _finish(snap: Snapshot, started: float) -> Snapshot:
    snap.elapsed_ms = int((time.monotonic() - started) * 1000)
    snap.extracted_at = now_iso()
    if snap.text:
        snap.text_hash = hashlib.sha256(snap.text.encode("utf-8")).hexdigest()
    if snap.description:
        snap.description_hash = hashlib.sha256(snap.description.encode("utf-8")).hexdigest()
    return snap


def extract_text_file(blob: Path, sha: str, kind: str, limits: AttachmentLimits = LIMITS) -> Snapshot:
    """TXT / Markdown. Encoding policy: UTF-8 only (a BOM is allowed) — the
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


def _windows_job(pid: int, memory: int):
    """A Job Object that caps the child's memory and kills it when closed."""
    try:
        import win32api
        import win32con
        import win32job
    except ImportError:
        return None
    try:
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["ProcessMemoryLimit"] = memory
        info["BasicLimitInformation"]["LimitFlags"] = (
            win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | win32job.JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        )
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
        try:
            win32job.AssignProcessToJobObject(job, handle)
        finally:
            win32api.CloseHandle(handle)
        return job
    except Exception:  # noqa: BLE001 — the timeout still applies
        return None


def _posix_limits(memory: int):
    def apply() -> None:  # pragma: no cover — POSIX only
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))

    return apply


def run_pdf_worker(blob: Path, limits: AttachmentLimits = LIMITS) -> tuple[dict[str, Any], dict[str, Any]]:
    """(worker result, what isolation was enforced). One child per document,
    killed on timeout; never raises."""
    cmd = [sys.executable, "-I", str(WORKER), str(blob), str(limits.pdf_max_pages), str(limits.extract_max_chars)]
    posix = os.name != "nt"
    isolation = {"process": True, "timeout_s": limits.pdf_timeout_s, "memory_limit": False}
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=0 if posix else subprocess.CREATE_NO_WINDOW,
            preexec_fn=_posix_limits(limits.pdf_worker_memory_bytes) if posix else None,  # noqa: PLW1509
        )
    except OSError:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    job = None if posix else _windows_job(proc.pid, limits.pdf_worker_memory_bytes)
    isolation["memory_limit"] = posix or job is not None
    try:
        out, _ = proc.communicate(timeout=limits.pdf_timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return {"ok": False, "code": "PDF_TIMEOUT"}, isolation
    finally:
        if job is not None:
            try:  # measured, not estimated: the child's peak memory
                import win32job

                info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
                isolation["peak_memory_bytes"] = int(info["PeakProcessMemoryUsed"])
            except Exception:  # noqa: BLE001
                pass
            job.Close()  # KILL_ON_JOB_CLOSE: nothing outlives this call
    if proc.returncode != 0 or not out:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    try:
        result = json.loads(out)
    except ValueError:
        return {"ok": False, "code": "WORKER_FAILED"}, isolation
    return (result if isinstance(result, dict) else {"ok": False, "code": "WORKER_FAILED"}), isolation


def extract_pdf(blob: Path, sha: str, limits: AttachmentLimits = LIMITS, slots: Optional[threading.Semaphore] = None) -> Snapshot:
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
    # A scan may still carry stray characters (page numbers): under ~4 real
    # characters a page on average, there is no text layer worth the name.
    if sum(len(re.sub(r"\s", "", p)) for p in pages) < 4 * max(1, len(pages)):
        snap.status, snap.failure_code = NO_TEXT, "SCANNED_NO_TEXT"
        return _finish(snap, started)
    parts, bounds, offset = [], [], 0
    for p in pages:
        if parts:
            offset += 2  # the "\n\n" between pages belongs to neither
        bounds.append([offset, offset + len(p)])
        parts.append(p)
        offset += len(p)
    snap.status, snap.text, snap.pages = READY, "\n\n".join(parts), bounds
    return _finish(snap, started)


__all__ = ["DETERMINISTIC", "FAILED", "NO_TEXT", "READY", "REASONS", "Snapshot", "SnapshotStore",
           "extract_pdf", "extract_text_file", "normalize", "run_pdf_worker", "version_for"]
