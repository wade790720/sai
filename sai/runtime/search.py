"""LIVING-004C: governed search discovery (ADR-054, provider per ADR-055).

Owner-approved v0.1 (2026-09-27): a search provider behind this Query Gateway
(Tavily by owner decision ADR-055; the Brave adapter stays available);
search off by default and separately permitted per Workspace; an explicit
per-run consent receipt, separate from starting research (I3 unchanged); at
most 5 searches per ResearchRun in total; a local monthly search ceiling kept
apart from model usage; every executed query listed afterwards.

Per exact query:

  consent receipt  -> explicit per-run UI grant for the configured route
                      (provider + egress host); never inferred
  run budget       -> max searches for the whole ResearchRun, retries and
                      provider switches included
  cancel/deadline  -> checked before every search; a call past the deadline is
                      abandoned (ABANDONED_NOT_TERMINATED) and billed UNKNOWN
  QueryGateway     -> the EXACT outbound query, fail closed: an allowed origin
                      label (USER_ORIGIN / NORMALIZED / RESEARCH_DERIVED), no
                      secret or personal pattern, and no term drawn from the
                      Workspace's private material that the person did not
                      write in this question (Controlled Semantic Expansion)
  monthly budget   -> atomic local reservation before the call, settled after,
                      in the provider's own unit (Tavily credits, Brave USD),
                      a LOCAL ceiling, not a provider billing guarantee
  adapter          -> provider-neutral; returns transient leads (URL + rank)
  audit            -> sanitized query, origin, provider, time, status, billing
                      outcome, never provider titles, snippets, rankings, raw
                      payloads or result URLs; only Sources Sai later fetched
                      itself are persisted (owner storage policy; Brave API
                      terms §3(b))
"""

from __future__ import annotations

import json
import re
import threading
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.vocabulary import DEFAULT_WORKSPACE_ID, WorkspaceScope

MAX_QUERY_CHARS = 200
ORIGINS = frozenset({"USER_ORIGIN", "NORMALIZED", "RESEARCH_DERIVED"})
#: LIVING-004C: why a requested web search did not run (shown to the person).
SEARCH_REFUSALS = (
    "SEARCH_DISABLED",
    "WORKSPACE_NOT_PERMITTED",
    "READING_DISABLED",
    "NOT_CONFIGURED",
    "CONSENT_INVALID",
    "MONTHLY_BUDGET",
    "PRIVATE_TERMS_UNAVAILABLE",
    "RESEARCH_RECORD_UNREADABLE",
    "CERTIFICATE_FILE",
)
DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "provider": "tavily",
    "max_searches_per_run": 5,
    "results_per_query": 5,
    "timeout_seconds": 10,
}
#: Per provider: route, key name and the provider's OWN budget unit.
PROVIDERS: dict[str, dict[str, Any]] = {
    # Tavily Researcher (free): 1,000 credits / month; basic search = 1 credit (verified 2026-09-27)
    "tavily": {"egress_host": "api.tavily.com", "key_env": "TAVILY_API_KEY", "budget_unit": "credits",
               "cost_per_search": 1, "monthly_budget": 1000, "search_depth": "basic"},
    # Brave Search plan: $5 per 1,000 requests (verified 2026-09-26)
    "brave": {"egress_host": "api.search.brave.com", "key_env": "BRAVE_SEARCH_API_KEY", "budget_unit": "usd",
              "cost_per_search": 0.005, "monthly_budget": 5.0},
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def config_for(provider: str, **overrides: Any) -> dict[str, Any]:
    """Resolved settings for one provider: DEFAULTS, then its PROVIDERS entry,
    then overrides. An unknown provider resolves to search OFF."""
    if provider not in PROVIDERS:
        return {**DEFAULTS, **PROVIDERS["tavily"], "provider": provider, "enabled": False}
    return {**DEFAULTS, **PROVIDERS[provider], "provider": provider, **overrides}


def search_config() -> dict[str, Any]:
    """config/sai.yaml research.search resolved for the selected provider.
    Missing config = search off."""
    try:
        from sai.paths import load_yaml

        raw = dict(((load_yaml("config/sai.yaml") or {}).get("research") or {}).get("search") or {})
    except Exception:
        raw = {}
    provider = str(raw.get("provider") or DEFAULTS["provider"])
    per = dict((raw.get("providers") or {}).get(provider) or {})
    common = {k: v for k, v in raw.items() if k in DEFAULTS and k != "provider"}
    return config_for(provider, **{k: v for k, v in per.items() if k in PROVIDERS.get(provider, {})}, **common)


def build_adapter(cfg: dict[str, Any]) -> Any:
    """The configured provider's adapter (constructing one sends nothing)."""
    if cfg.get("provider") == "brave":
        return BraveSearchAdapter(key_env=str(cfg["key_env"]), count=int(cfg["results_per_query"]),
                                  timeout=float(cfg["timeout_seconds"]))
    return TavilySearchAdapter(key_env=str(cfg["key_env"]), max_results=int(cfg["results_per_query"]),
                               search_depth=str(cfg.get("search_depth") or "basic"),
                               timeout=float(cfg["timeout_seconds"]))


@dataclass(frozen=True)
class SearchConsent:
    """One person's explicit grant for ONE logical ResearchRun."""

    research_run_id: str
    client_turn_id: str
    provider: str
    egress_host: str
    max_searches: int
    scope: str
    granted_at: str
    source: str = "UI_EXPLICIT"


def consent_from_request(
    raw: Any, *, config: dict[str, Any], research_run_id: str, client_turn_id: str, scope: str
) -> SearchConsent | None:
    """Fail closed: search disabled, a missing/ambiguous grant, or a grant for a
    route other than the configured one is no consent (ADR-049's exact-route rule)."""
    if not config.get("enabled") or not isinstance(raw, dict) or not client_turn_id:
        return None
    if raw.get("granted") is not True:
        return None
    if raw.get("provider") != config.get("provider") or raw.get("egress_host") != config.get("egress_host"):
        return None
    cap = int(config.get("max_searches_per_run") or 0)
    asked = raw.get("max_searches")
    if not isinstance(asked, int) or isinstance(asked, bool) or not 0 < asked <= cap:
        return None
    return SearchConsent(research_run_id=research_run_id, client_turn_id=client_turn_id,
                         provider=config["provider"], egress_host=config["egress_host"], max_searches=asked,
                         scope=scope.strip()[:1000], granted_at=_now().isoformat(timespec="seconds"))

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d().-]{7,}\d")
_PATH = re.compile(r"(?:[A-Za-z]:\\|\\\\|(?:^|\s)/(?:home|users|etc|var|tmp)/)", re.IGNORECASE)
_URL = re.compile(r"https?://", re.IGNORECASE)


def _terms(text: str) -> set[str]:
    from sai.runtime.lexical_bridge import scoring_tokens

    return {t for t in scoring_tokens(text or "") if (len(t) >= 4 if t.isascii() else len(t) >= 2)}


#: Text that no query may quote: as text, or as words that were split before, sorted.
PrivateText = str | list[str]

#: How much of a request a research run keeps as text.
REQUEST_CHARS = 4000


def stored_request(text: str) -> dict[str, Any]:
    """What a research run keeps of the person's request: its start as text and, of the rest, only the words
    that a later search may not carry. A row without `request_schema` is older and has no such words."""
    start = text[:REQUEST_CHARS]
    return {"request_schema": 2, "request": start, "request_terms": sorted(_terms(text) - _terms(start))}


def no_search_yet() -> dict[str, Any]:
    """What a new research run keeps about its web search."""
    return {
        "requested": False,
        "consent": None,
        "refused": None,
        "calls": 0,
        "cost": 0.0,
        "unit": None,
        "audit": [],
        "unfetched_leads": 0,
        "skipped_leads": 0,
    }


def _holds(words: list[str], term: str) -> bool:
    at = bisect_left(words, term)
    return at < len(words) and words[at] == term


def private_terms(private_texts: Iterable[PrivateText], question: str, queries: Iterable[str]) -> set[str]:
    """Terms of these queries that appear in the Workspace's private material but NOT
    in what the person asked now. A query carrying one is refused: that is how a
    Personal Context / Memory / Knowledge / history / attachment word would leak.
    The result covers these queries only; another query needs its own call."""
    from sai.text_fold import fold_script

    open_terms = {t: t.casefold() for q in queries for t in _terms(q) - _terms(question)}
    denied: set[str] = set()
    for text in private_texts:
        if isinstance(text, str):
            # Splitting every text into terms takes most of the time, so only a text that holds the letters is split.
            folded = fold_script(text).casefold()
            if not any(letters in folded for letters in open_terms.values()):
                continue
            found = open_terms.keys() & _terms(text)
        else:
            found = {term for term in open_terms if _holds(text, term)}
        denied |= found
        for term in found:
            del open_terms[term]
    return denied


def check_query(
    query: str, origin: Any, *, denied_terms: set[str], question: str | None = None
) -> tuple[str | None, str | None]:
    """(outbound query, None) or (None, reason). Checks the exact text that would
    be sent, not the instructions a model was given. The origin label is the
    planner's claim: an unknown or malformed label is refused, and USER_ORIGIN
    is verified against the question itself (every word must be the person's).
    NORMALIZED / RESEARCH_DERIVED cannot be verified lexically; the caller runs a
    separate grounding check on them (ResearchService._search_grounding)."""
    from sai.models.secrets import redact

    if not isinstance(origin, str) or origin not in ORIGINS:
        return None, "BAD_ORIGIN"
    q = " ".join(str(query or "").split())
    if not q:
        return None, "EMPTY"
    if len(q) > MAX_QUERY_CHARS:
        return None, "TOO_LONG"
    if redact(q) != q:
        return None, "SECRET"
    phone = any(sum(ch.isdigit() for ch in m) >= 9 for m in _PHONE.findall(q))
    if _EMAIL.search(q) or phone or _PATH.search(q) or _URL.search(q):
        return None, "PERSONAL_DATA"
    if _terms(q) & denied_terms:
        return None, "PRIVATE_TERM"
    if origin == "USER_ORIGIN" and question is not None:
        from sai.runtime.lexical_bridge import scoring_tokens

        if scoring_tokens(q) - scoring_tokens(question) - {"or", "and", "vs"}:
            return None, "FORGED_ORIGIN"
    return q, None


class SearchBudget:
    """A LOCAL monthly ceiling for ONE provider's search spend, in that
    provider's unit (Tavily credits, Brave USD). Model usage is accounted
    elsewhere. Reserved before each search at `cost_per_search`, settled after
    it (at the provider-reported amount when it reports one). Reserved, billed
    and unknown outcomes (abandoned / timed out) all count as spent; only a
    provider-confirmed unbilled failure releases. It cannot stop a provider from
    billing a request already sent."""

    def __init__(
        self,
        path: Path | None,
        *,
        monthly_limit: float,
        cost_per_search: float,
        unit: str = "credits",
        provider: str = "tavily",
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        self.path, self.limit, self.price = path, float(monthly_limit), float(cost_per_search)
        self.scope = WorkspaceScope(workspace_id)
        self.unit, self.provider, self.workspace_id = unit, provider, self.scope.workspace_id
        self._lock = threading.Lock()
        self._rows: dict[str, dict[str, Any]] = {}
        self.load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if path is not None:
            rows, self.load_stats = read_jsonl_safe(path)
            for row in rows:
                if "id" in row:
                    row.setdefault("workspace_id", DEFAULT_WORKSPACE_ID)
                    self._rows[row["id"]] = row

    def _write(self, row: dict[str, Any]) -> None:
        self._rows[row["id"]] = row
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(self.path, json.dumps(row))

    def spent(self, month: str | None = None) -> float:
        month = month or _now().strftime("%Y-%m")
        return round(
            sum(
                r["cost"]
                for r in self._rows.values()
                if self.scope.owns(r)
                and r["month"] == month
                and r["state"] != "NOT_BILLED"
                and r.get("provider", self.provider) == self.provider
            ),
            6,
        )

    def has_room(self, month: str | None = None) -> bool:
        return self.spent(month) + self.price <= self.limit + 1e-9

    def reserve(self, research_run_id: str) -> str | None:
        with self._lock:
            month = _now().strftime("%Y-%m")
            if not self.has_room(month):
                return None
            rid = f"sres_{uuid4().hex[:12]}"
            self._write({"id": rid, "research_run_id": research_run_id, "month": month, "provider": self.provider,
                         "workspace_id": self.workspace_id,
                         "unit": self.unit, "cost": self.price, "state": "RESERVED",
                         "at": _now().isoformat(timespec="seconds")})
            return rid

    def settle(self, reservation_id: str, outcome: str, actual: float | None = None) -> float:
        """Settle once; returns the cost counted. `actual` = what the provider
        reported for a billed call (e.g. Tavily usage.credits)."""
        if outcome not in ("BILLED", "NOT_BILLED", "UNKNOWN"):
            raise ValueError(outcome)
        with self._lock:
            found = self._rows.get(reservation_id)
            if found is None or not self.scope.owns(found):
                raise KeyError(reservation_id)
            row = dict(found)
            if row["state"] != "RESERVED":
                return float(row["cost"]) if row["state"] != "NOT_BILLED" else 0.0
            if outcome == "BILLED" and actual is not None and actual >= 0:
                row["cost"] = float(actual)
            row.update(state=outcome, settled_at=_now().isoformat(timespec="seconds"))
            self._write(row)
            return 0.0 if outcome == "NOT_BILLED" else float(row["cost"])


@dataclass(frozen=True)
class SearchLead:
    """A discovered URL: TRANSIENT, never persisted and never evidence. It
    becomes a Source only after Sai fetches it itself (Read-Now / SafeFetcher)."""

    url: str
    rank: int


@dataclass
class SearchResponse:
    status: str
    leads: list[SearchLead] = field(default_factory=list)
    billed: bool | None = None
    error_code: str | None = None
    cost: float | None = None


class SearchAdapter(Protocol):
    provider: str
    egress_host: str
    #: False for a managed tool that runs model-generated queries itself.
    exact_query_preflight: bool

    def configured(self) -> bool: ...

    def search(self, query: str) -> SearchResponse: ...


class BraveSearchAdapter:
    """Brave Web Search API. One GET per query, no retries (a retry would be a
    second billable search). The key comes from the server environment only and
    is never returned, logged or stored. `transport` exists for tests (an
    httpx.MockTransport); production uses the real network."""

    provider = "brave"
    egress_host = "api.search.brave.com"
    exact_query_preflight = True
    URL = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, *, key_env: str = "BRAVE_SEARCH_API_KEY", count: int = 5, timeout: float = 10.0,
                 transport: Any = None) -> None:
        self.key_env, self.count, self.timeout, self.transport = key_env, count, timeout, transport

    def _key(self) -> str | None:
        from sai.models.secrets import get_api_key

        return get_api_key(self.key_env)

    def configured(self) -> bool:
        return self._key() is not None

    def search(self, query: str) -> SearchResponse:
        import httpx

        from sai.models.base import CertificateFileError, http_client

        key = self._key()
        if key is None:
            return SearchResponse("ERROR", billed=False, error_code="NOT_CONFIGURED")
        headers = {"Accept": "application/json", "X-Subscription-Token": key}
        params: dict[str, str | int] = {"q": query, "count": self.count, "safesearch": "moderate"}
        try:
            with http_client(
                self.URL, timeout=self.timeout, transport=self.transport, follow_redirects=False
            ) as client:
                r = client.get(self.URL, params=params, headers=headers)
        except CertificateFileError:
            return SearchResponse("ERROR", billed=False, error_code="CERTIFICATE_FILE")
        except httpx.HTTPError as exc:
            return SearchResponse("ERROR", billed=None, error_code=type(exc).__name__)
        if r.status_code != 200:
            return SearchResponse("ERROR", billed=None, error_code=f"HTTP_{r.status_code}")
        try:
            results = ((r.json() or {}).get("web") or {}).get("results") or []
        except ValueError:
            return SearchResponse("ERROR", billed=True, error_code="BAD_JSON")
        leads = [SearchLead(url=str(x["url"]), rank=i) for i, x in enumerate(results)
                 if isinstance(x, dict) and str(x.get("url", "")).startswith(("https://", "http://"))]
        return SearchResponse("OK" if leads else "EMPTY", leads=leads, billed=True)


class TavilySearchAdapter:
    """Tavily Search API. One POST per query, no retries, basic depth (1 credit),
    no LLM answer, no raw content, no images, no auto-parameters (which could
    raise the depth and the cost). The key comes from the server environment
    only (TAVILY_API_KEY) and is never returned, logged or stored. `transport`
    exists for tests (an httpx.MockTransport)."""

    provider = "tavily"
    egress_host = "api.tavily.com"
    exact_query_preflight = True
    URL = "https://api.tavily.com/search"

    def __init__(self, *, key_env: str = "TAVILY_API_KEY", max_results: int = 5, search_depth: str = "basic",
                 timeout: float = 10.0, transport: Any = None) -> None:
        self.key_env, self.max_results, self.timeout, self.transport = key_env, max_results, timeout, transport
        self.search_depth = search_depth if search_depth in ("basic", "fast", "ultra-fast") else "basic"

    def _key(self) -> str | None:
        from sai.models.secrets import get_api_key

        return get_api_key(self.key_env)

    def configured(self) -> bool:
        return self._key() is not None

    def body(self, query: str) -> dict[str, Any]:
        body = {"query": query, "search_depth": self.search_depth, "max_results": self.max_results,
                "include_answer": False, "include_raw_content": False, "include_images": False,
                "include_favicon": False, "auto_parameters": False, "include_usage": True}
        return body

    def search(self, query: str) -> SearchResponse:
        import httpx

        from sai.models.base import CertificateFileError, http_client

        key = self._key()
        if key is None:
            return SearchResponse("ERROR", billed=False, error_code="NOT_CONFIGURED")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            with http_client(
                self.URL, timeout=self.timeout, transport=self.transport, follow_redirects=False
            ) as client:
                r = client.post(self.URL, json=self.body(query), headers=headers)
        except CertificateFileError:
            return SearchResponse("ERROR", billed=False, error_code="CERTIFICATE_FILE")
        except httpx.HTTPError as exc:
            return SearchResponse("ERROR", billed=None, error_code=type(exc).__name__)
        if r.status_code != 200:
            return SearchResponse("ERROR", billed=None, error_code=f"HTTP_{r.status_code}")
        try:
            data = r.json() or {}
            results = data.get("results") or []
        except ValueError:
            return SearchResponse("ERROR", billed=True, error_code="BAD_JSON")
        credits = (data.get("usage") or {}).get("credits") if isinstance(data.get("usage"), dict) else None
        cost = float(credits) if isinstance(credits, (int, float)) and not isinstance(credits, bool) else None
        leads = [SearchLead(url=str(x["url"]), rank=i) for i, x in enumerate(results)
                 if isinstance(x, dict) and str(x.get("url", "")).startswith(("https://", "http://"))]
        return SearchResponse("OK" if leads else "EMPTY", leads=leads, billed=True, cost=cost)


class MockSearchAdapter:
    """MOCK. Synthetic results; records every query it was handed."""

    provider = "mock-search"
    egress_host = "search.mock.invalid"
    exact_query_preflight = True

    def __init__(
        self,
        results: dict[str, list[str]] | None = None,
        *,
        fail: str | None = None,
        billed_on_error: bool | None = False,
        on_search: Callable[[str], None] | None = None,
    ) -> None:
        self.results, self.fail, self.billed_on_error, self.on_search = results or {}, fail, billed_on_error, on_search
        self.queries: list[str] = []
        self.api_key = "mock-key-never-logged"

    def configured(self) -> bool:
        return True

    def search(self, query: str) -> SearchResponse:
        self.queries.append(query)
        if self.on_search:
            self.on_search(query)
        if self.fail:
            return SearchResponse("ERROR", billed=self.billed_on_error, error_code=self.fail)
        hits = self.results.get(query, [])
        return SearchResponse("OK" if hits else "EMPTY", billed=True,
                              leads=[SearchLead(url=u, rank=i) for i, u in enumerate(hits)])


class Abandoned(Exception):
    """The search call outlived the deadline (raised by the caller's invoke)."""


@dataclass
class SearchSession:
    """Runs searches for ONE ResearchRun. `stop()` returns a reason (CANCELLED /
    TIME_BUDGET) when no new search may start; `invoke` runs the blocking call
    (the ResearchCoordinator passes its deadline-bounded runner)."""

    consent: SearchConsent | None
    budget: SearchBudget
    denied_terms: set[str] = field(default_factory=set)
    stop: Callable[[], str | None] = lambda: None
    invoke: Callable[[Callable[[], Any]], Any] = lambda fn: fn()
    audit: list[dict[str, Any]] = field(default_factory=list)
    calls: int = 0

    def search(
        self, adapter: SearchAdapter, query: str, origin: Any = "USER_ORIGIN"
    ) -> tuple[list[SearchLead], str | None]:
        """(transient leads, refusal reason). Every refusal happens before anything leaves Sai."""
        c = self.consent
        if c is None:
            return [], "NO_CONSENT"
        if (adapter.provider, adapter.egress_host) != (c.provider, c.egress_host):
            return [], "ROUTE_NOT_CONSENTED"
        if not adapter.exact_query_preflight:
            return [], "PREFLIGHT_UNAVAILABLE"
        if not adapter.configured():
            return [], "NOT_CONFIGURED"
        reason = self.stop()
        if reason:
            return [], reason
        if self.calls >= c.max_searches:
            return [], "RUN_SEARCH_LIMIT"
        outbound, why = check_query(query, origin, denied_terms=self.denied_terms, question=c.scope)
        if outbound is None:
            self.audit.append(self._row(None, origin, "REFUSED", None, None, f"GATEWAY_{why}"))
            return [], f"GATEWAY_{why}"
        reservation = self.budget.reserve(c.research_run_id)
        if reservation is None:
            return [], "MONTHLY_BUDGET"
        self.calls += 1
        try:
            resp = self.invoke(lambda: adapter.search(outbound))
        except Abandoned:
            self.budget.settle(reservation, "UNKNOWN")
            self.audit.append(self._row(outbound, origin, "ABANDONED", reservation, "UNKNOWN", "TIME_BUDGET"))
            raise
        except Exception:
            self.budget.settle(reservation, "UNKNOWN")
            self.audit.append(self._row(outbound, origin, "ERROR", reservation, "UNKNOWN", "ADAPTER_EXCEPTION"))
            return [], "PROVIDER_FAILURE"
        outcome = "BILLED" if resp.billed else ("NOT_BILLED" if resp.billed is False else "UNKNOWN")
        counted = self.budget.settle(reservation, outcome, resp.cost)
        if resp.error_code == "CERTIFICATE_FILE":
            self.calls -= 1  # nothing left Sai
            return [], resp.error_code
        row = self._row(outbound, origin, resp.status, reservation, outcome, resp.error_code, counted)
        row["lead_count"] = len(resp.leads)
        self.audit.append(row)
        return (resp.leads, None) if resp.status != "ERROR" else ([], "PROVIDER_FAILURE")

    def refuse(self, origin: Any, reason: str) -> None:
        """Record a query refused before it could leave (its text is not kept)."""
        if self.consent is not None:
            self.audit.append(self._row(None, origin, "REFUSED", None, None, reason))

    def note_origin_downgrade(self, origin: Any) -> None:
        """The planner said USER_ORIGIN; the words are not the person's.

        The query continues as RESEARCH_DERIVED and still has to pass grounding.
        Its text is not kept here, only an executed search stores a query.
        """
        if self.consent is not None:
            self.audit.append(self._row(None, origin, "DOWNGRADED", None, None, "GATEWAY_ORIGIN_DOWNGRADED"))

    def _row(
        self,
        query: str | None,
        origin: Any,
        status: str,
        reservation: str | None,
        outcome: str | None,
        error: str | None,
        cost: float | None = None,
    ) -> dict[str, Any]:
        c = self.consent
        assert c is not None
        if cost is None:
            cost = self.budget.price if outcome in ("BILLED", "UNKNOWN") else 0.0
        return {
            "query": query,
            "origin": origin if isinstance(origin, str) and origin in ORIGINS else None, "provider": c.provider,
            "status": status, "error_code": error, "reservation_id": reservation, "billing_outcome": outcome,
            "cost": cost, "unit": self.budget.unit,
            "executed_at": _now().isoformat(timespec="seconds"), "source_refs": [],
        }
