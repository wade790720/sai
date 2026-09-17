"""Notion HTTP client — read-only, narrow, and structurally unable to write.

Follows the same shape as the model provider adapters in sai/models/providers:
httpx with an injectable transport, no SDK, and nothing provider-shaped
escaping into Knowledge Core.

READ-ONLY IS ENFORCED BY THE ENDPOINT ALLOW-LIST, NOT BY DISCIPLINE
-------------------------------------------------------------------
`_request` refuses any method/path pair that is not in `_READ_ENDPOINTS`.
There is no create/update/delete/archive method on this class, so the usual
guarantee ("we just did not call it") holds — but a future edit that adds one
would still have to get past the allow-list, and a test asserts it cannot.

API VERSION
-----------
`Notion-Version: 2026-03-11`. In this generation a Database CONTAINS one or
more Data Sources, and the rows live on the data source rather than on the
database. Code written against 2022-era examples reads `database.properties`
as the schema; that assumption is wrong here and is not made anywhere in this
module.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Iterator, Optional, Protocol

import httpx

from sai.models.secrets import get_api_key, redact

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2026-03-11"
NOTION_TOKEN_ENV = "NOTION_TOKEN"

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
MAX_RETRY_SLEEP_SECONDS = 30.0
DEFAULT_PAGE_SIZE = 100

# Every endpoint this connector is allowed to touch. Notion models two reads
# as POST (search, and querying a data source), which is why the method is
# part of the pattern rather than a blanket "GET only" rule.
_READ_ENDPOINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GET", re.compile(r"^/users/me$")),
    ("GET", re.compile(r"^/pages/[A-Za-z0-9-]+$")),
    ("GET", re.compile(r"^/blocks/[A-Za-z0-9-]+/children$")),
    ("GET", re.compile(r"^/databases/[A-Za-z0-9-]+$")),
    ("GET", re.compile(r"^/data_sources/[A-Za-z0-9-]+$")),
    ("POST", re.compile(r"^/search$")),
    ("POST", re.compile(r"^/data_sources/[A-Za-z0-9-]+/query$")),
)


class NotionError(RuntimeError):
    """Base error. `hint` is what the person can actually do about it."""

    code = "notion_error"

    def __init__(self, message: str, *, hint: str = "", status: Optional[int] = None) -> None:
        super().__init__(redact(message))
        self.hint = hint
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": redact(str(self)),
            "hint": self.hint,
            "status": self.status,
        }


class NotionTokenMissing(NotionError):
    code = "token_missing"


class NotionUnauthorized(NotionError):
    code = "unauthorized"


class NotionForbidden(NotionError):
    """403 — the integration exists but may not see this object.

    Deliberately distinct from NotionNotFound. Collapsing permission failure
    into absence produces "your Notion looks empty", which is a lie that
    costs trust at exactly the moment the person is deciding whether to
    believe anything Sai says about their data.
    """

    code = "forbidden"


class NotionNotFound(NotionError):
    code = "not_found"


class NotionRateLimited(NotionError):
    code = "rate_limited"


class NotionTransportError(NotionError):
    code = "transport_error"


class NotionResponseError(NotionError):
    code = "malformed_response"


class NotionWriteForbidden(NotionError):
    """A non-read endpoint was requested. LIVING-002A is read-only."""

    code = "write_forbidden"


class NotionCredentials(Protocol):
    """The seam a future per-user OAuth provider replaces.

    The client never reads an environment variable itself, so swapping this
    out does not touch the client, the adapter, or SourceEnvelope.
    """

    def token(self) -> Optional[str]:
        ...

    def describe(self) -> str:
        """How the credential was obtained — for errors. Never the value."""
        ...


class EnvNotionCredentials:
    """Local single-user mode: an integration token from the environment.

    Resolved through the same `get_api_key` path the model providers use, so
    `.env.local` works and the value never reaches YAML, logs or git.
    """

    def __init__(self, env_name: str = NOTION_TOKEN_ENV) -> None:
        self.env_name = env_name

    def token(self) -> Optional[str]:
        return get_api_key(self.env_name)

    def describe(self) -> str:
        return f"environment variable {self.env_name}"


class StaticNotionCredentials:
    """For tests and for a future credential provider that already holds the
    token. Never constructed from user input at runtime."""

    def __init__(self, value: Optional[str], *, label: str = "provided credential") -> None:
        self._value = value
        self._label = label

    def token(self) -> Optional[str]:
        return (self._value or "").strip() or None

    def describe(self) -> str:
        return self._label


class NotionClient:
    """Read-only Notion API client with pagination and bounded retry."""

    def __init__(
        self,
        credentials: Optional[NotionCredentials] = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Optional[httpx.BaseTransport] = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
        api_version: str = NOTION_VERSION,
    ) -> None:
        self._credentials = credentials if credentials is not None else EnvNotionCredentials()
        self._timeout = timeout
        self._transport = transport
        self._max_retries = max(0, int(max_retries))
        self._sleep = sleep
        self.api_version = api_version

    # -- auth ---------------------------------------------------------------

    def configured(self) -> bool:
        return self._credentials.token() is not None

    def _auth_header(self) -> str:
        token = self._credentials.token()
        if not token:
            raise NotionTokenMissing(
                "no Notion token available",
                hint=(
                    f"set one via {self._credentials.describe()} — create an internal "
                    "integration at https://www.notion.so/my-integrations, then share "
                    "the pages you want Sai to read with it"
                ),
            )
        return f"Bearer {token}"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": self._auth_header(),
            "Notion-Version": self.api_version,
            "Content-Type": "application/json",
        }

    # -- transport ----------------------------------------------------------

    @staticmethod
    def _assert_read_only(method: str, path: str) -> None:
        for allowed_method, pattern in _READ_ENDPOINTS:
            if method == allowed_method and pattern.match(path):
                return
        raise NotionWriteForbidden(
            f"{method} {path} is not a read endpoint — this connector is read-only",
            hint="LIVING-002A never writes back to Notion",
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        method = method.upper()
        self._assert_read_only(method, path)
        url = f"{NOTION_API_BASE}{path}"

        attempt = 0
        while True:
            try:
                with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                    response = client.request(
                        method, url, headers=self._headers(), json=json_body, params=params
                    )
            except httpx.TimeoutException as exc:
                if attempt < self._max_retries:
                    attempt += 1
                    self._sleep(_backoff(attempt))
                    continue
                raise NotionTransportError(
                    f"Notion request timed out after {self._timeout}s: {method} {path}",
                    hint="check the network, or raise the timeout",
                ) from exc
            except httpx.HTTPError as exc:
                raise NotionTransportError(
                    f"Notion request failed: {redact(str(exc))}",
                    hint="check the network connection",
                ) from exc

            status = response.status_code

            if status == 429:
                if attempt < self._max_retries:
                    attempt += 1
                    self._sleep(_retry_after(response, attempt))
                    continue
                raise NotionRateLimited(
                    "Notion rate limit reached and the bounded retries are exhausted",
                    hint="wait a moment and import again — import fewer pages at once",
                    status=status,
                )

            if status >= 500:
                if attempt < self._max_retries:
                    attempt += 1
                    self._sleep(_backoff(attempt))
                    continue
                raise NotionTransportError(
                    f"Notion returned {status} and retries are exhausted",
                    hint="Notion may be having an incident; try again later",
                    status=status,
                )

            if status in (200, 201):
                return _parse_json(response, method, path)

            raise _error_for(status, response, method, path)

    # -- pagination ---------------------------------------------------------

    def _paginate(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_items: Optional[int] = None,
    ) -> Iterator[dict[str, Any]]:
        """Follow has_more / next_cursor to the end, or to an explicit cap.

        Stopping at the first 100 results is the classic Notion bug: it does
        not fail, it silently imports the first part of a page and calls it
        the page.
        """
        cursor: Optional[str] = None
        yielded = 0
        seen_cursors: set[str] = set()

        while True:
            body = dict(json_body or {})
            query = dict(params or {})
            if method == "POST":
                body["page_size"] = page_size
                if cursor:
                    body["start_cursor"] = cursor
            else:
                query["page_size"] = page_size
                if cursor:
                    query["start_cursor"] = cursor

            payload = self._request(
                method,
                path,
                json_body=body if method == "POST" else None,
                params=query if method == "GET" else None,
            )
            results = payload.get("results")
            if not isinstance(results, list):
                raise NotionResponseError(
                    f"expected a results list from {method} {path}",
                    hint="the API response shape changed, or this is not a list endpoint",
                )

            for item in results:
                if isinstance(item, dict):
                    yield item
                    yielded += 1
                    if max_items is not None and yielded >= max_items:
                        return

            if not payload.get("has_more"):
                return
            next_cursor = payload.get("next_cursor")
            if not next_cursor or not isinstance(next_cursor, str):
                # has_more with no usable cursor would loop forever.
                return
            if next_cursor in seen_cursors:
                raise NotionResponseError(
                    f"Notion returned a repeating cursor for {path}",
                    hint="stopped rather than paginate forever",
                )
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    # -- reads --------------------------------------------------------------

    def whoami(self) -> dict[str, Any]:
        """The integration's own identity. Used for `external_scope`, and as
        the cheapest way to tell "bad token" from "page not shared"."""
        return self._request("GET", "/users/me")

    def retrieve_page(self, page_id: str) -> dict[str, Any]:
        return self._request("GET", f"/pages/{page_id}")

    def block_children(
        self, block_id: str, *, max_items: Optional[int] = None
    ) -> Iterator[dict[str, Any]]:
        yield from self._paginate(
            "GET", f"/blocks/{block_id}/children", max_items=max_items
        )

    def search_pages(
        self, query: str = "", *, max_items: Optional[int] = 50
    ) -> Iterator[dict[str, Any]]:
        body: dict[str, Any] = {"filter": {"property": "object", "value": "page"}}
        if query:
            body["query"] = query
        yield from self._paginate("POST", "/search", json_body=body, max_items=max_items)

    def retrieve_database(self, database_id: str) -> dict[str, Any]:
        """A Database in this API generation is a CONTAINER of data sources.

        Callers wanting the row schema must go on to the data source; see
        `data_sources_of`.
        """
        return self._request("GET", f"/databases/{database_id}")

    def retrieve_data_source(self, data_source_id: str) -> dict[str, Any]:
        return self._request("GET", f"/data_sources/{data_source_id}")

    @staticmethod
    def data_sources_of(database: dict[str, Any]) -> list[dict[str, Any]]:
        """The data sources a database contains.

        Returns [] rather than raising when the key is absent: a caller that
        asks this question needs to be able to say "this database exposes
        none to us", which is different from a crash.
        """
        raw = database.get("data_sources")
        return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _backoff(attempt: int) -> float:
    return min(MAX_RETRY_SLEEP_SECONDS, float(2 ** (attempt - 1)))


def _retry_after(response: httpx.Response, attempt: int) -> float:
    raw = response.headers.get("Retry-After") or response.headers.get("retry-after")
    if raw:
        try:
            return min(MAX_RETRY_SLEEP_SECONDS, max(0.0, float(raw)))
        except (TypeError, ValueError):
            pass
    return _backoff(attempt)


def _parse_json(response: httpx.Response, method: str, path: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001
        raise NotionResponseError(
            f"Notion returned a non-JSON body for {method} {path}",
            hint="an upstream proxy may have replaced the response",
            status=response.status_code,
        ) from exc
    if not isinstance(payload, dict):
        raise NotionResponseError(
            f"Notion returned {type(payload).__name__}, expected an object, for {method} {path}",
            status=response.status_code,
        )
    return payload


def _error_for(
    status: int, response: httpx.Response, method: str, path: str
) -> NotionError:
    detail = ""
    try:
        body = response.json()
        if isinstance(body, dict):
            detail = str(body.get("message") or body.get("code") or "")
    except Exception:  # noqa: BLE001 — an unreadable error body is not the error
        detail = ""
    suffix = f": {detail}" if detail else ""

    if status == 401:
        return NotionUnauthorized(
            f"Notion rejected the token{suffix}",
            hint="the integration token is wrong, revoked, or from another workspace",
            status=status,
        )
    if status == 403:
        return NotionForbidden(
            f"Notion refused access to {path}{suffix}",
            hint=(
                "the token is valid but this object is not shared with the integration — "
                "open the page in Notion, then Share → add your Sai integration"
            ),
            status=status,
        )
    if status == 404:
        return NotionNotFound(
            f"Notion has no object at {path}{suffix}",
            hint=(
                "check the id — note that a page which exists but is NOT shared with "
                "the integration can also report as not found"
            ),
            status=status,
        )
    if status == 400:
        return NotionResponseError(
            f"Notion rejected the request to {path}{suffix}",
            hint="the id may be malformed, or the API version may not support this call",
            status=status,
        )
    return NotionError(
        f"Notion returned {status} for {method} {path}{suffix}",
        hint="unexpected status",
        status=status,
    )
