"""One model request of a Library job: what it may cost, and when it is counted."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from sai.knowledge.auto_growth_guard import PromptChanged
from sai.models.egress import host_moved


def estimate_tokens(request: Any) -> int:
    """An upper bound: one token per character in, plus the whole answer allowance."""
    return len(request.system or "") + len(request.prompt or "") + int(request.max_tokens or 0)


def grant_models(grant: dict[str, Any]) -> list[str]:
    """ADR-087: the models a grant covers. A grant written before ADR-087 names one model and keeps it."""
    if "chain" in grant:
        return list(grant.get("chain") or [])
    return [grant["model"]] if grant.get("model") else []


def grant_problem(grant: dict[str, Any] | None, *, now: datetime | None = None, paid: bool = False) -> str | None:
    """Why this grant cannot pay for another call now, or None.

    paid: the next model of a request this grant already paid for (ADR-087). Only
    revocation and expiry stop it; its call and tokens were counted once.
    """
    if grant is None:
        return "grant_missing"
    if grant.get("revoked_at"):
        return "grant_revoked"
    if datetime.fromisoformat(grant["expires_at"]) <= (now or datetime.now(timezone.utc)):
        return "grant_expired"
    if not paid and int(grant.get("used_calls") or 0) >= int(grant.get("max_calls") or 0):
        return "calls_used_up"
    return None


def host_problem(router: Any, grant: dict[str, Any] | None) -> str | None:
    """Why the service of this grant may not get another call, or None."""
    return "egress_host_changed" if grant and host_moved(router, grant) else None


def budget_problem(grant: dict[str, Any], tokens: int) -> str | None:
    left = int(grant["max_tokens"]) - int(grant["used_tokens_est"])
    if tokens > left:
        return f"token_budget: needs about {tokens}, {left} left"
    if grant.get("max_cost_usd") is not None:
        cost = (int(grant["used_tokens_est"]) + tokens) / 1_000_000 * float(grant["price_per_mtok_usd"])
        if cost > float(grant["max_cost_usd"]):
            return f"cost_budget: about {cost:.4f} USD"
    return None


class _NotPaid(RuntimeError):
    """The grant stopped paying between the budget check and the first request."""


class _Counted:
    """The router of one batch or naming call. `count` writes a billable call just before it leaves, and returns what
    takes those rows back when the request stays here after all; `due` says the next one is billable. `calls` is how
    many left, and `out` is True while a request has no answer."""

    def __init__(self, router: Any, count: Callable[[], Callable[[], None]]) -> None:
        self._router, self._count = router, count
        self.due, self.calls, self.out = True, 0, False
        #: False when the person took something away since the prompt was built (PromptInUse sets it).
        self.unchanged: Callable[[], bool] = lambda: True

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, request: Any, **kwargs: Any) -> Any:
        take_back = self._count() if self.due else None
        try:
            if not self.unchanged():  # asked with the locks behind it, right before the send
                raise PromptChanged
        except Exception:
            if take_back is not None:
                take_back()
            raise
        if self.due:
            self.due = False
            self.calls += 1
        self.out = True
        response = self._router.generate_request(request, **kwargs)
        self.out = False
        return response
