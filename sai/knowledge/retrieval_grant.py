"""The retrieval grant for Sai's server on this computer (ADR-134 point 6).

Text sent to a server on this computer stays on it, so its grant asks only before a download. Its grant follows an
engine change whose weights are already on disk, and it renews once a period, after its expiry too, with that period's
use back at 0. An engine whose weights must be downloaded waits for the person (problem `weights`). A host outside
this computer keeps ADR-108.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from sai.knowledge.standing_grant import PERIOD, RENEW_WITHIN


def loopback(jobs: Any, grant: dict[str, Any]) -> bool:
    """The grant and the current engine are Sai's server on this computer: only then does the runtime have a service."""
    embedder, service = getattr(jobs.retrieval, "embedder", None), getattr(jobs.retrieval, "service", None)
    return embedder is not None and service is not None and grant["egress_host"] == embedder.host == service.engine.host


def refresh(jobs: Any, grant: dict[str, Any] | None) -> dict[str, Any] | None:
    """The grant after the rows this point adds, written under the caller's grant lock."""
    from sai.knowledge import library_jobs as lj

    if grant is None or not loopback(jobs, grant):
        return grant
    embedder, now, added = jobs.retrieval.embedder, lj._now(), False
    models = [embedder.embedding_model, embedder.rerank_model]
    if (grant["provider"], grant["models"]) != (embedder.name, models) and jobs.retrieval.service.has_weights():
        switched = {**grant, "provider": embedder.name, "models": models, "at": lj._iso(now)}
        jobs._append(jobs.grants_file, lj._patch(grant, switched))
        added = True
    # Renewed whatever the engine, so a grant whose engine still needs weights says weights, not grant_expired.
    expires = datetime.fromisoformat(grant["expires_at"])
    if expires - now <= RENEW_WITHIN:
        until = lj._iso(max(expires, now) + PERIOD)
        row = {"id": grant["id"], "type": "renewed", "purpose": lj.RETRIEVAL, "workspace_id": grant["workspace_id"]}
        jobs._append(
            jobs.grants_file, {**row, "expires_at": until, "period_started_at": lj._iso(now), "at": lj._iso(now)}
        )
        write_use(jobs, {"v": 1, "grant_id": grant["id"], "used_calls": 0, "used_tokens_est": 0, "at": lj._iso(now)})
        added = True
    return jobs._latest(jobs.grants_file)[grant["id"]] if added else grant


def write_use(jobs: Any, row: dict[str, Any]) -> None:
    """Replace retrieval_use.json with this row; the grant file does not grow with use."""
    jobs.retrieval_use_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = jobs.retrieval_use_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(row), encoding="utf-8")
    os.replace(tmp, jobs.retrieval_use_file)
    jobs._retrieval_used = row
