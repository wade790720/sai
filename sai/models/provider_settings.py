"""Provider preferences — which model, whether the route is on (RUNTIME-SETTINGS-002).

Not secrets, so not `.env.local`: choosing `qwen-plus-latest` should not mean
hand-editing the file that holds the keys. Stored in the gitignored
`data/settings/providers.json`; keys stay exactly where they were.

Precedence, highest first, and shown in the UI as `model_source`:
  settings (this file)  >  environment ({NAME}_MODEL)  >  config/models.yaml
Settings win so that what the page shows is what runs. An environment value
the page is overriding is shown beside it, not hidden.

RUNTIME-SETTINGS-002.4: optional per-(provider, model) SAI_TRACKED quota
baselines live under `quotas` in the same file — never credentials.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.vocabulary import DEFAULT_WORKSPACE_ID

MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}$")
DATE_ID = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def default_path() -> Path:
    from sai.paths import get_data_dir

    return get_data_dir() / "settings" / "providers.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# MODEL-CHAIN-001: a one-time free allocation (not a monthly window).
QUOTA_WINDOW_ALLOCATION = "allocation"

# MODEL-CHAIN-SETTINGS-001: the Owner's provider order; bump when the shape changes.
CHAIN_VERSION = 1
PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# ADR-073 / ADR-074: each Reflex switch is off unless the person turns it on.
REFLEX_SWITCHES = ("jev_shadow", "jev_domain_shadow", "domain_names")


class ProviderSettingsStore:
    """`path=None` keeps everything in memory (tests, throwaway routers)."""

    def __init__(self, path: Optional[Path] = None, *, workspace_id: str = DEFAULT_WORKSPACE_ID) -> None:
        self.path = path
        self.workspace_id = workspace_id
        # Which Workspace wrote the file last; a file from before stamping is the local one.
        self.file_workspace_id = DEFAULT_WORKSPACE_ID
        # One writer at a time: read paths (e.g. revoking a stale receipt) also persist.
        self._persist_lock = threading.Lock()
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
        if path is not None and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                self._data = {k: dict(v) for k, v in (raw.get("providers") or {}).items()}
                self._read_now = dict(raw.get("read_now") or {})
                self._research_search = dict(raw.get("research_search") or {})
                self._reflex = dict(raw.get("reflex") or {})
                self._chain = dict(raw.get("chain") or {})
                self.file_workspace_id = str(raw.get("workspace_id") or DEFAULT_WORKSPACE_ID)
                # RUNTIME-SETTINGS-GROQ-001: "llama4" became "groq". Only the
                # on/off choice carries over — its model was the retired one.
                old = self._data.pop("llama4", None)
                if old and "groq" not in self._data and "enabled" in old:
                    self._data["groq"] = {"enabled": old["enabled"]}
            except (OSError, ValueError, AttributeError):
                self._data = {}  # a corrupt preference file must not stop Sai

    def get(self, provider: str) -> dict[str, Any]:
        return dict(self._data.get(provider) or {})

    def _persist(self) -> None:
        if self.path is None:
            return
        with self._persist_lock:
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

    def get_read_now(self) -> dict[str, Any]:
        return dict(self._read_now)

    def update_read_now(self, *, youtube_model_transcript: bool) -> dict[str, Any]:
        if not isinstance(youtube_model_transcript, bool):
            raise ValueError("youtube_model_transcript must be true or false")
        self._read_now["youtube_model_transcript"] = youtube_model_transcript
        self._persist()
        return dict(self._read_now)

    def get_reflex(self) -> dict[str, Any]:
        return dict(self._reflex)

    def update_reflex(self, **switches: Any) -> dict[str, Any]:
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
        self._research_search.setdefault("workspaces", {})[str(workspace_id)] = allowed
        if not allowed:  # ADR-066: re-allowing never silently re-arms automatic search
            self.set_standing_consent(workspace_id=str(workspace_id), receipt=None)
        self._persist()
        return allowed

    # ADR-066: the person's standing web-search consent, one receipt per Workspace.
    def standing_consent(self, workspace_id: str) -> Optional[dict[str, Any]]:
        """The active (not revoked) receipt, or None."""
        rec = (self._research_search.get("standing") or {}).get(workspace_id)
        return dict(rec) if isinstance(rec, dict) and not rec.get("revoked_at") else None

    def set_standing_consent(self, *, workspace_id: str, receipt: Optional[dict[str, Any]]) -> None:
        """Grant with a receipt, or revoke with None (the old receipt keeps its revoked_at)."""
        if receipt is None and workspace_id not in (self._research_search.get("standing") or {}):
            return  # nothing to revoke; keep the file unchanged
        book = self._research_search.setdefault("standing", {})
        if receipt is not None:
            book[str(workspace_id)] = {**receipt, "revoked_at": None}
        elif isinstance(book.get(workspace_id), dict) and not book[workspace_id].get("revoked_at"):
            book[workspace_id] = {**book[workspace_id], "revoked_at": _now_iso()}
        self._persist()

    def get_quota(self, provider: str, model: str) -> Optional[dict[str, Any]]:
        quotas = (self._data.get(provider) or {}).get("quotas") or {}
        raw = quotas.get(model)
        return dict(raw) if isinstance(raw, dict) else None

    def update_quota(
        self,
        provider: str,
        model: str,
        *,
        total: int,
        baseline_used: int,
        label: str = "免費額度",
        expiration: Optional[str] = None,
        window: Optional[str] = None,
        clear: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Set or clear SAI_TRACKED quota for one (provider, model). No secrets.

        MODEL-CHAIN-001: `total` is the budget in tokens and `expiration` the
        date it ends. `window="allocation"` marks a one-time free allocation
        (not monthly): when it runs out, the route waits until `expiration`."""
        if not MODEL_ID.match(model):
            raise ValueError("invalid model id")
        entry = self._data.setdefault(provider, {})
        quotas: dict[str, Any] = dict(entry.get("quotas") or {})
        if clear:
            quotas.pop(model, None)
            if quotas:
                entry["quotas"] = quotas
            else:
                entry.pop("quotas", None)
            self._persist()
            return None
        total_i = int(total)
        baseline_i = int(baseline_used)
        if total_i <= 0:
            raise ValueError("quota total must be > 0")
        if baseline_i < 0:
            raise ValueError("baseline_used must be >= 0")
        exp = (expiration or "").strip() or None
        if exp is not None and not DATE_ID.match(exp):
            raise ValueError("expiration must be YYYY-MM-DD")
        if window not in (None, "", QUOTA_WINDOW_ALLOCATION):
            raise ValueError(f"window must be {QUOTA_WINDOW_ALLOCATION!r}")
        record = {
            "source": "SAI_TRACKED",
            "label": (label or "免費額度").strip()[:64] or "免費額度",
            "total": total_i,
            "baseline_used": baseline_i,
            "baseline_at": _now_iso(),
            "expiration": exp,
            **({"window": QUOTA_WINDOW_ALLOCATION} if window else {}),
        }
        quotas[model] = record
        entry["quotas"] = quotas
        self._persist()
        return dict(record)
