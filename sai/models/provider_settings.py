"""Provider preferences — which model, whether the route is on (RUNTIME-SETTINGS-002).

Not secrets, so not `.env.local`: choosing `qwen-plus-latest` should not mean
hand-editing the file that holds the keys. Stored in the gitignored
`data/settings/providers.json`; keys stay exactly where they were.

Precedence, highest first, and shown in the UI as `model_source`:
  settings (this file)  >  environment ({NAME}_MODEL)  >  config/models.yaml
Settings win so that what the page shows is what runs. An environment value
the page is overriding is shown beside it, not hidden.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.jsonl_store import keep_unreadable
from sai.vocabulary import DEFAULT_WORKSPACE_ID


class UnreadableNotKept(OSError):
    """SAI-485: the file did not load and no copy of it could be made, so a save must not replace it."""

_log = logging.getLogger(__name__)

MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}$")


def default_path() -> Path:
    from sai.paths import get_data_dir

    return get_data_dir() / "settings" / "providers.json"


def revoked_marker(path: Path) -> Path:
    """SAI-497: revocations the last save could not write, {workspace_id: revoked_at}, beside providers.json."""
    return path.with_name(path.stem + ".revoked.json")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# MODEL-CHAIN-SETTINGS-001: the Owner's provider order; bump when the shape changes.
CHAIN_VERSION = 1
PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# ADR-073 / ADR-074: each Reflex switch is off unless the person turns it on.
# jev_evidence_formal (ADR-121): off by default; on, Jev may make a ledger row stricter once the gate is met.
REFLEX_SWITCHES = ("jev_shadow", "jev_domain_shadow", "domain_names", "jev_evidence_formal")


class ProviderSettingsStore:
    """`path=None` keeps everything in memory (tests, throwaway routers)."""

    def __init__(self, path: Optional[Path] = None, *, workspace_id: str = DEFAULT_WORKSPACE_ID) -> None:
        self.path = path
        self.workspace_id = workspace_id
        # Which Workspace wrote the file last; a file from before stamping is the local one.
        self.file_workspace_id = DEFAULT_WORKSPACE_ID
        # One writer at a time: read paths (e.g. revoking a stale receipt) also persist.
        self._persist_lock = threading.RLock()
        self._data: dict[str, dict[str, Any]] = {}
        # RUNTIME-SETTINGS-003: Read-Now preferences share this file (not
        # secrets, same persistence contract); providers never see them.
        self._read_now: dict[str, Any] = {}
        # LIVING-004C: which Workspaces may use web search (off unless set).
        self._research_search: dict[str, Any] = {}
        # ADR-073: Reflex shadow switch (off unless set; the key stays in the environment).
        self._reflex: dict[str, Any] = {}
        # {version, order, fallback}; empty = no Owner order, the built-in one applies.
        self._chain: dict[str, Any] = {}
        # {tenant_id: {version, tenant_id, done_at}}: which Workspaces finished the first-run flow.
        self._first_run: dict[str, Any] = {}
        # 1 when the file exists but did not load, so Settings can say so.
        self.skipped_files = 0
        # SAI-485: the copy of that unreadable file, made before any save replaces it.
        self.kept_aside: Optional[Path] = None
        if path is not None and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                self._data = {k: dict(v) for k, v in (raw.get("providers") or {}).items()}
                self._read_now = dict(raw.get("read_now") or {})
                self._research_search = dict(raw.get("research_search") or {})
                self._reflex = dict(raw.get("reflex") or {})
                self._chain = dict(raw.get("chain") or {})
                self._first_run = dict(raw.get("first_run") or {})
                self.file_workspace_id = str(raw.get("workspace_id") or DEFAULT_WORKSPACE_ID)
                # RUNTIME-SETTINGS-GROQ-001: "llama4" became "groq". Only the
                # on/off choice carries over — its model was the retired one.
                old = self._data.pop("llama4", None)
                if old and "groq" not in self._data and "enabled" in old:
                    self._data["groq"] = {"enabled": old["enabled"]}
            except (OSError, ValueError, AttributeError, TypeError):
                self._data = {}  # a corrupt preference file must not stop Sai
                self.skipped_files = 1
                self.kept_aside = keep_unreadable(path)
        # SAI-497: a revocation a refused save could not write; applied after the file, so it fails closed.
        self._unsaved_revokes: dict[str, str] = self._read_revoked_marker()
        for ws, stamp in self._unsaved_revokes.items():
            self._revoke(ws, disallow=True, stamp=stamp, baseline=False)
        # SAI-497: what the file says now; a save that fails puts memory back to it.
        self._saved = self._state()

    _STATE = ("_data", "_read_now", "_research_search", "_reflex", "_chain", "_first_run")

    def _state(self) -> dict[str, Any]:
        return {name: copy.deepcopy(getattr(self, name)) for name in self._STATE}

    def _read_revoked_marker(self) -> dict[str, str]:
        if self.path is None:
            return {}
        marker = revoked_marker(self.path)
        if not marker.is_file():
            return {}
        try:
            raw = json.loads(marker.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("not an object")
            return {str(ws): str(stamp or _now_iso()) for ws, stamp in raw.items()}
        except (OSError, ValueError):
            aside = keep_unreadable(marker)
            _log.error("unreadable %s: revoking every Workspace in the settings; kept aside as %s", marker.name, aside)
            # Fail closed: which Workspace was revoked is unknown, so every one the file names is revoked.
            rs = self._research_search
            revoked = {str(ws): _now_iso() for ws in {*(rs.get("workspaces") or {}), *(rs.get("standing") or {})}}
            try:  # keep it on disk until a good save: a restart before then must still revoke
                marker.write_text(json.dumps(revoked, indent=2), encoding="utf-8")
            except OSError:
                pass  # the unreadable marker stays and revokes again at the next start
            return revoked

    def get(self, provider: str) -> dict[str, Any]:
        return dict(self._data.get(provider) or {})

    def _persist(self) -> None:
        if self.path is None:
            return
        with self._persist_lock:
            try:
                self._write()
            except BaseException:
                for name, value in copy.deepcopy(self._saved).items():
                    setattr(self, name, value)
                if self._unsaved_revokes:
                    self._write_revoked_marker()
                raise
            self._saved = self._state()
            if self._unsaved_revokes:  # the file now holds them
                self._unsaved_revokes = {}
                try:
                    revoked_marker(self.path).unlink(missing_ok=True)
                except OSError:
                    _log.exception("could not remove %s; it is applied again at the next start", revoked_marker(self.path).name)

    def _write_revoked_marker(self) -> None:
        # A plain write to another file: whatever blocks replacing providers.json may not block this one.
        assert self.path is not None
        try:
            revoked_marker(self.path).write_text(json.dumps(self._unsaved_revokes, indent=2), encoding="utf-8")
        except OSError:
            _log.exception("could not keep the unsaved revocation in %s", revoked_marker(self.path).name)

    def _write(self) -> None:
        assert self.path is not None
        with self._persist_lock:
            if self.skipped_files and self.kept_aside is None:
                self.kept_aside = keep_unreadable(self.path)
                if self.kept_aside is None:
                    raise UnreadableNotKept(f"{self.path.name} did not load and no copy of it could be kept; not replacing it")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            body: dict[str, Any] = {"workspace_id": self.workspace_id, "providers": self._data}
            if self._read_now:
                body["read_now"] = self._read_now
            if self._research_search:
                body["research_search"] = self._research_search
            if self._reflex:
                body["reflex"] = self._reflex
            if self._chain:
                body["chain"] = self._chain
            if self._first_run:
                body["first_run"] = self._first_run
            text = json.dumps(body, indent=2)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise

    def update(
        self, provider: str, *, model: Optional[str] = None, enabled: Optional[bool] = None
    ) -> dict[str, Any]:
        with self._persist_lock:
            entry = self._data.setdefault(provider, {})
            if model == "":
                # "" drops the stored choice: the route falls back to env / config (Codex: its own default).
                entry.pop("model", None)
            elif model is not None:
                if not MODEL_ID.match(model):
                    raise ValueError("invalid model id")
                entry["model"] = model
            if enabled is not None:
                entry["enabled"] = bool(enabled)
            self._persist()
            return dict(entry)

    def get_chain(self) -> dict[str, Any]:
        """{"order": [...], "fallback": {name: bool}}; both empty when never set."""
        order = [str(n) for n in (self._chain.get("order") or []) if isinstance(n, str)]
        fallback = {str(k): v for k, v in (self._chain.get("fallback") or {}).items() if isinstance(v, bool)}
        return {"order": order, "fallback": fallback}

    def chain_saved(self) -> bool:
        return bool(self._chain)

    def update_chain(self, *, order: Any, fallback: Any) -> dict[str, Any]:
        with self._persist_lock:
            if not isinstance(order, list) or not all(isinstance(n, str) and PROVIDER_ID.match(n) for n in order):
                raise ValueError("order must be a list of provider ids")
            if len(set(order)) != len(order):
                raise ValueError("order repeats a provider")
            if not isinstance(fallback, dict) or not all(
                isinstance(k, str) and PROVIDER_ID.match(k) and isinstance(v, bool) for k, v in fallback.items()
            ):
                raise ValueError("fallback must map provider ids to true or false")
            self._chain = {"version": CHAIN_VERSION, "order": list(order), "fallback": dict(fallback)}
            self._persist()
            return self.get_chain()

    def first_run_done(self, tenant_id: str) -> bool:
        return isinstance(self._first_run.get(tenant_id), dict)

    def mark_first_run_done(self, tenant_id: str) -> None:
        with self._persist_lock:
            if self.first_run_done(tenant_id):
                return  # idempotent: the first completion time stays
            self._first_run[tenant_id] = {"version": 1, "tenant_id": tenant_id,
                                          "done_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            self._persist()

    def get_read_now(self) -> dict[str, Any]:
        return dict(self._read_now)

    def update_read_now(self, *, youtube_model_transcript: bool) -> dict[str, Any]:
        with self._persist_lock:
            if not isinstance(youtube_model_transcript, bool):
                raise ValueError("youtube_model_transcript must be true or false")
            self._read_now["youtube_model_transcript"] = youtube_model_transcript
            self._persist()
            return dict(self._read_now)

    def get_reflex(self) -> dict[str, Any]:
        return dict(self._reflex)

    def update_reflex(self, **switches: Any) -> dict[str, Any]:
        with self._persist_lock:
            if not switches:
                raise ValueError("expected one of " + ", ".join(REFLEX_SWITCHES))
            for name, value in switches.items():
                if name not in REFLEX_SWITCHES:
                    raise ValueError(f"unknown switch {name}")
                if not isinstance(value, bool):
                    raise ValueError(f"{name} must be true or false")
            self._reflex.update(switches)
            self._persist()
            return dict(self._reflex)

    def research_search_allowed(self, workspace_id: str) -> bool:
        return (self._research_search.get("workspaces") or {}).get(workspace_id) is True

    def update_research_search(self, *, workspace_id: str, allowed: bool) -> bool:
        if not isinstance(allowed, bool):
            raise ValueError("workspace_allowed must be true or false")
        with self._persist_lock:
            if allowed:
                self._research_search.setdefault("workspaces", {})[str(workspace_id)] = True
            else:  # ADR-066: re-allowing never silently re-arms automatic search
                self._revoke(str(workspace_id), disallow=True)
            self._persist()
        return allowed

    def _revoke(self, workspace_id: str, *, disallow: bool, stamp: Optional[str] = None, baseline: bool = True) -> None:
        """Fail closed: a revocation also goes into the rollback baseline, so a refused save keeps search off."""
        stamp = stamp or _now_iso()
        if baseline and self.path is not None:
            self._unsaved_revokes.setdefault(workspace_id, stamp)
        books = (self._research_search, self._saved["_research_search"]) if baseline else (self._research_search,)
        for book in books:
            if disallow:
                book.setdefault("workspaces", {})[workspace_id] = False
            rec = (book.get("standing") or {}).get(workspace_id)
            if isinstance(rec, dict) and not rec.get("revoked_at"):
                book["standing"][workspace_id] = {**rec, "revoked_at": stamp}

    # ADR-066: the person's standing web-search consent, one receipt per Workspace.
    def standing_consent(self, workspace_id: str) -> Optional[dict[str, Any]]:
        """The active (not revoked) receipt, or None."""
        rec = (self._research_search.get("standing") or {}).get(workspace_id)
        return dict(rec) if isinstance(rec, dict) and not rec.get("revoked_at") else None

    def set_standing_consent(self, *, workspace_id: str, receipt: Optional[dict[str, Any]]) -> None:
        """Grant with a receipt, or revoke with None (the old receipt keeps its revoked_at)."""
        with self._persist_lock:
            if receipt is None and workspace_id not in (self._research_search.get("standing") or {}):
                return  # nothing to revoke; keep the file unchanged
            if receipt is not None:
                self._research_search.setdefault("standing", {})[str(workspace_id)] = {**receipt, "revoked_at": None}
            else:
                self._revoke(workspace_id, disallow=False)
            self._persist()
