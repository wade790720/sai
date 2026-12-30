"""Research runs under /v1/research."""

from __future__ import annotations

from sai.models.secrets import scrub_secrets
from sai.runtime.core import SaiCore
from sai.runtime.research_service import research_summary
from sai.runtime.routes._handler import Body, Handler, Qs


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/research":
            try:
                limit = max(1, min(int((qs.get("limit") or ["20"])[0]), 100))
            except ValueError:
                limit = 20
            runs = core.research.store.list(workspace_id=core.workspace_id, limit=limit)
            h._json(200, {"ok": True, "runs": [scrub_secrets(research_summary(r)) for r in runs]})
            return

        if path.startswith("/v1/research/"):
            rec = core.research.store.get(path[len("/v1/research/") :])
            if rec is None or rec.get("workspace_id") != core.workspace_id:
                h._json(404, {"ok": False, "error": "research_run_not_found"})
                return
            rec.pop("request_terms", None)  # only the search gateway reads them
            h._json(200, {"ok": True, "run": scrub_secrets(rec)})
            return

    if method == "POST":
        if path.startswith("/v1/research/") and path.endswith(("/preview", "/propose")) and "/claims/" in path:
            # LIVING-004D: /preview is read-only; /propose (OQ-028) saves ONE CLAIM
            # Knowledge Candidate for the person's explicit click, idempotently.
            parts = path.split("/")
            try:
                idx = int(parts[5]) if len(parts) == 7 and parts[4] == "claims" else -1
            except ValueError:
                idx = -1
            rid = parts[3] if len(parts) == 7 else ""
            wording = data.get("wording") if isinstance(data.get("wording"), str) else None
            if parts[-1] == "propose":
                try:
                    out = core.research_claim_propose(rid, idx, wording=wording)
                except ValueError as exc:
                    h._json(409, {"ok": False, "error": "research_claim_not_eligible", "reason": str(exc)})
                    return
                if out is None:
                    h._json(404, {"ok": False, "error": "research_claim_not_found"})
                    return
                h._json(200, {"ok": True, **scrub_secrets(out)})
                return
            preview = core.research_claim_preview(rid, idx, wording=wording)
            if preview is None:
                h._json(404, {"ok": False, "error": "research_claim_not_found"})
                return
            h._json(200, {"ok": True, "preview": scrub_secrets(preview)})
            return

        if path == "/v1/research/cancel":
            # LIVING-004B: cooperative, idempotent; a finished run is returned unchanged.
            rec = core.research_cancel(
                client_turn_id=str(data.get("client_turn_id") or "") or None,
                research_run_id=str(data.get("research_run_id") or "") or None,
            )
            if rec is None:
                h._json(404, {"ok": False, "error": "research_run_not_found"})
                return
            h._json(200, {"ok": True, "run": scrub_secrets(research_summary(rec))})
            return

    h._json(404, {"ok": False, "error": "not_found"})
