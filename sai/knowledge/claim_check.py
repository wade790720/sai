"""The semantic support check of one topic's claims (ADR-088, ADR-112 §6 and §13 item 1). The Owner starts it.

`preview` reads the claim store and the answering route and sends nothing: opening the topic page or a review
never calls a model. `run` checks the consent against a fresh preview (ADR-085 point 2: purpose, the exact
evidence set, one provider and its model chain), makes one support.model_check call on what support.to_ask
selects, and writes each label with ClaimStore.set_support.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional

from sai.knowledge.claims import ClaimError, ClaimStore
from sai.runtime import support, understand

PURPOSE = understand.PURPOSE


def _scope(evidence_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()[:16]


def _plan(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], topic_id: str,
          ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not topic_id:
        raise ClaimError("scope_required", 400)
    provider, model = route
    asked = store.to_check(topic_id)
    models = ([model] if model else understand.support_models(router, provider)) if provider else []
    error = "no_model" if not provider else ("nothing_to_check" if not asked else None)
    # Sai has no price table (ADR-085 point 7): the estimate is in tokens, one per character, an upper bound.
    tokens = len(support.SUPPORT_SYSTEM) + len(support.model_prompt(asked)) + support.MODEL_OUTPUT_TOKENS if asked else 0
    view = {"ok": error is None, "error": error, "purpose": PURPOSE, "topic_id": topic_id, "provider": provider,
            "models": models, "evidence": len(asked), "calls": 1 if asked else 0, "tokens_est": tokens,
            "price": None, "scope": _scope([r["id"] for r in asked])}
    return view, asked


def preview(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], topic_id: str) -> dict[str, Any]:
    """What a check would send and to whom. Sends nothing."""
    return _plan(store, router, route, topic_id)[0]


def run(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], body: dict[str, Any]) -> dict[str, Any]:
    extra = sorted(set(body) - {"consent", "topic_id"})
    if extra:
        raise ClaimError("field_not_allowed", 400, fields=extra)
    consent = body.get("consent")
    if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
        raise ClaimError("consent_required", 400)
    topic_id = str(body.get("topic_id") or "").strip()
    shown, asked = _plan(store, router, route, topic_id)
    if shown["error"]:
        raise ClaimError(shown["error"], 409)
    for field in ("provider", "models", "scope"):
        if consent.get(field) != shown[field]:
            raise ClaimError("consent_mismatch", 409, reason=f"{field}_changed")
    provider, model = shown["provider"], route[1]
    labels, record = support.model_check(
        router, asked, provider=provider, models=shown["models"], purpose=PURPOSE,
        metadata={"extra_body": {"enable_thinking": False}} if understand.thinking_off(provider, model, router) else None)
    if record.get("error"):
        raise ClaimError("model_failed", 502, reason=record["error"], asked=record.get("asked", 0))
    answered = record.get("answered_model") or model or (shown["models"][0] if shown["models"] else "")
    if not answered:
        raise ClaimError("model_failed", 502, reason="no_model_name", asked=record.get("asked", 0))
    for evidence_id, label in labels.items():
        store.set_support(evidence_id, label, f"{provider}/{answered}", support.SUPPORT_VERSION)
    claims, integrity = store.read(topic_id=topic_id)
    return {"ok": True, "provider": provider, "model": answered, "asked": record.get("asked", 0),
            "labelled": len(labels), "claims": [c.model_dump(mode="json") for c in claims], "integrity": integrity}


__all__ = ["PURPOSE", "preview", "run"]
