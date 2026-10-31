"""Capture surface — SAI-V4-PRODUCTION-M5 (ADR-067, SPEC `capture_surface`).

The browser extension pairs with one Workspace through a one-time code, then
sends highlights and person-sent timed transcripts with a capture token. The
token is stored only as its sha256 and grants nothing outside /v1/capture/*.

Storage (gitignored): data/capture/pairing.json {workspace_id: {token_sha256,
extension_origin, created_at}} and data/capture/transcripts/<video_id>.json
{workspace_id: record}. Pending codes live in memory only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.errors import PersistenceError
from sai.paths import get_sai_root

CODE_TTL_S = 300
MAX_CODE_ATTEMPTS = 5
MAX_TRANSCRIPT_LINES = 4000
MAX_TRANSCRIPT_BYTES = 400 * 1024
MAX_LINE_CHARS = 500
MAX_META_CHARS = 200
EXTENSION_ORIGIN = re.compile(r"chrome-extension://[a-p]{32}")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
CHALLENGE = re.compile(r"[0-9a-f]{32,128}")


class CaptureError(ValueError):
    """A refused capture operation; `status` is the HTTP answer."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _text(value: Any, limit: int, code: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise CaptureError(code)
    return value.strip()


class CaptureStore:
    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._dir = Path(persist_dir) if persist_dir else get_sai_root() / "data" / "capture"
        self._codes: dict[str, dict[str, Any]] = {}  # workspace_id -> {code, expires, attempts}
        self._pairings: dict[str, dict[str, Any]] = self._read(self._dir / "pairing.json") if persist else {}
        # A pairing file that exists but does not parse reads as "not paired"; health reports it.
        self._degraded = bool(persist and not self._pairings and (self._dir / "pairing.json").is_file()
                              and (self._dir / "pairing.json").stat().st_size > 2)
        self._transcripts: dict[str, dict[str, Any]] = {}  # memory-only mode

    # -- files ---------------------------------------------------------------

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, path: Path, data: dict[str, Any]) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            tmp.replace(path)
        except OSError as err:
            raise PersistenceError(subsystem="capture_store", operation="write", path_category="capture",
                                   cause=err) from err

    def stats(self) -> dict[str, Any]:
        return {"persistent": self._persist, "pairings": len(self._pairings), "skipped_files": int(self._degraded),
                "degraded": self._degraded}

    def _save_pairings(self) -> None:
        if self._persist:
            self._write(self._dir / "pairing.json", self._pairings)

    # -- pairing -------------------------------------------------------------

    def new_code(self, workspace_id: str) -> dict[str, Any]:
        """One active code per Workspace; a new one replaces the old."""
        code = f"{secrets.randbelow(10**6):06d}"
        expires = time.time() + CODE_TTL_S
        with self._lock:
            self._codes[workspace_id] = {"code": code, "expires": expires, "attempts": 0}
        return {"code": code,
                "expires_at": datetime.fromtimestamp(expires, timezone.utc).isoformat(timespec="seconds")}

    def complete(self, workspace_id: str, code: Any, extension_origin: Any) -> str:
        if not (isinstance(extension_origin, str) and EXTENSION_ORIGIN.fullmatch(extension_origin)):
            raise CaptureError("invalid_extension_origin")
        if not isinstance(code, str):
            raise CaptureError("invalid_code", 401)
        with self._lock:
            pending = self._codes.get(workspace_id)
            if pending is None or time.time() > pending["expires"]:
                self._codes.pop(workspace_id, None)
                raise CaptureError("invalid_code", 401)
            if not hmac.compare_digest(code.encode("utf-8"), pending["code"].encode("utf-8")):
                pending["attempts"] += 1
                if pending["attempts"] >= MAX_CODE_ATTEMPTS:
                    self._codes.pop(workspace_id, None)  # the person must ask Settings for a new code
                raise CaptureError("invalid_code", 401)
            del self._codes[workspace_id]  # single use
            token = secrets.token_urlsafe(32)
            previous = self._pairings.get(workspace_id)
            self._pairings[workspace_id] = {"token_sha256": _sha(token), "extension_origin": extension_origin,
                                            "created_at": _utcnow()}
            try:
                self._save_pairings()
            except PersistenceError:
                if previous is None:
                    self._pairings.pop(workspace_id, None)
                else:
                    self._pairings[workspace_id] = previous
                raise
        return token

    def revoke(self, workspace_id: str) -> bool:
        with self._lock:
            previous = self._pairings.pop(workspace_id, None)
            self._codes.pop(workspace_id, None)
            if previous is not None:
                try:
                    self._save_pairings()
                except PersistenceError:
                    self._pairings[workspace_id] = previous  # memory keeps what the disk still says
                    raise
        return previous is not None

    def pairing(self, workspace_id: str) -> Optional[dict[str, Any]]:
        return self._pairings.get(workspace_id)

    def hello_proof(self, workspace_id: str, origin: Optional[str], challenge: Any) -> Optional[str]:
        """HMAC-SHA256(key=sha256(token) bytes, challenge) for this Workspace's pairing, else None.
        The extension computes the same from its stored token, so it can tell this runtime from a squatter.
        Origin may be absent (Chrome background GETs often omit it); when present it must match the pairing."""
        pair = self._pairings.get(workspace_id)
        if not (isinstance(challenge, str) and CHALLENGE.fullmatch(challenge)):
            raise CaptureError("invalid_challenge")
        if pair is None:
            return None
        if origin is not None and origin != pair["extension_origin"]:
            return None
        return hmac.new(bytes.fromhex(pair["token_sha256"]), challenge.encode(), hashlib.sha256).hexdigest()

    def check(self, workspace_id: str, token: Optional[str], origin: Optional[str]) -> Optional[tuple[int, str]]:
        """None when the request may use a capture route, else (status, error).
        CAPTURE-HELLO-ORIGIN-001: Chrome extension GETs often omit Origin; a matching
        token is enough when Origin is absent. A present Origin must still match."""
        pair = self._pairings.get(workspace_id)
        if pair is None or not token or not hmac.compare_digest(_sha(token), pair["token_sha256"]):
            return 401, "capture_unauthorized"
        if origin is not None and origin != pair["extension_origin"]:
            return 403, "forbidden_origin"
        return None

    # -- transcripts ---------------------------------------------------------

    def _tpath(self, video_id: str) -> Path:
        return self._dir / "transcripts" / f"{video_id}.json"

    def _by_ws(self, video_id: str) -> dict[str, Any]:
        if not self._persist:
            return self._transcripts.setdefault(video_id, {})
        return self._read(self._tpath(video_id))

    def save_transcript(self, workspace_id: str, data: dict[str, Any]) -> dict[str, Any]:
        video_id = data.get("video_id")
        if not (isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id)):
            raise CaptureError("invalid_video_id")
        lines = data.get("lines")
        if not isinstance(lines, list) or not lines:
            raise CaptureError("lines_required")
        if len(lines) > MAX_TRANSCRIPT_LINES:
            raise CaptureError("too_many_lines")
        clean, last = [], 0.0
        for line in lines:
            if not isinstance(line, dict) or not is_number(line.get("t")) or line["t"] < last:
                raise CaptureError("invalid_line_time")
            text = line.get("text")
            if not isinstance(text, str) or len(text) > MAX_LINE_CHARS:
                raise CaptureError("invalid_line_text")
            last = line["t"]
            clean.append({"t": line["t"], "text": text})
        record = {
            "video_id": video_id,
            "title": _text(data.get("title"), MAX_META_CHARS, "invalid_title"),
            "channel": _text(data.get("channel"), MAX_META_CHARS, "invalid_channel"),
            "lines": clean,
            "authority": "UNOFFICIAL",
            "claimed_origin": "youtube_caption_track_via_extension",
            "received_at": _utcnow(),
            "workspace": workspace_id,
        }
        if len(json.dumps(record, ensure_ascii=False).encode("utf-8")) > MAX_TRANSCRIPT_BYTES:
            raise CaptureError("transcript_too_large", 413)
        with self._lock:
            by_ws = self._by_ws(video_id)
            by_ws[workspace_id] = record
            if self._persist:
                self._write(self._tpath(video_id), by_ws)
        return record

    def transcript(self, workspace_id: str, video_id: str) -> Optional[dict[str, Any]]:
        if not VIDEO_ID.fullmatch(video_id or ""):
            return None
        return self._by_ws(video_id).get(workspace_id)

    def delete_transcript(self, workspace_id: str, video_id: str) -> bool:
        if not VIDEO_ID.fullmatch(video_id or ""):
            return False
        with self._lock:
            by_ws = self._by_ws(video_id)
            if by_ws.pop(workspace_id, None) is None:
                return False
            if self._persist:
                if by_ws:
                    self._write(self._tpath(video_id), by_ws)
                else:
                    self._tpath(video_id).unlink(missing_ok=True)
        return True
