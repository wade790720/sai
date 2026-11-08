"""LIVING-002A — Notion Source Connector.

Every request in here is served by an httpx MockTransport. No network, no
real token, no writes to real user data.

The questions being asked: does a real Notion page arrive in Sai intact and
attributable, does a permission failure stay distinguishable from an empty
workspace, and does importing a page still leave LIVING-001's guarantees
untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import pytest

from sai.cognition.capabilities import CAPABILITIES, CognitivePlane
from sai.cognition.source import SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.notion.adapter import (
    NotionAdapter,
    NotionInputError,
    parse_page_ref,
)
from sai.connectors.notion.client import (
    NOTION_VERSION,
    EnvNotionCredentials,
    NotionClient,
    NotionForbidden,
    NotionNotFound,
    NotionRateLimited,
    NotionResponseError,
    NotionTokenMissing,
    NotionTransportError,
    NotionUnauthorized,
    NotionWriteForbidden,
    StaticNotionCredentials,
)
from sai.connectors.notion.normalize import (
    blocks_to_text,
    page_title,
    page_to_markdown,
    rich_text_to_plain,
)

FAKE_TOKEN = "ntn_fake_token_for_tests_only_0000"
PAGE_ID = "11112222-3333-4444-5555-666677778888"
PAGE_ID_COMPACT = PAGE_ID.replace("-", "")


# =====================================================================
# fixtures / fakes
# =====================================================================


def rt(text: str, href: Optional[str] = None) -> list[dict[str, Any]]:
    return [{"type": "text", "plain_text": text, "href": href, "text": {"content": text}}]


def block(btype: str, *, id: str = "b1", has_children: bool = False, **body: Any) -> dict[str, Any]:
    return {"object": "block", "id": id, "type": btype, "has_children": has_children, btype: body}


def notion_page(**overrides: Any) -> dict[str, Any]:
    page = {
        "object": "page",
        "id": PAGE_ID,
        "created_time": "2026-02-01T10:00:00.000Z",
        "last_edited_time": "2026-03-05T12:30:00.000Z",
        "archived": False,
        "in_trash": False,
        "url": f"https://www.notion.so/Marketing-Strategy-{PAGE_ID_COMPACT}",
        # 2026-03-11: a page's parent can be a DATA SOURCE, not a database.
        "parent": {"type": "data_source_id", "data_source_id": "ds-abc"},
        "properties": {
            "名稱": {"id": "title", "type": "title", "title": rt("Marketing Strategy")}
        },
    }
    page.update(overrides)
    return page


class FakeNotion:
    """Routes httpx requests to canned responses, and records what was asked."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.routes: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.page = notion_page()
        self.children: dict[str, list[list[dict[str, Any]]]] = {}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def client(self, **kwargs: Any) -> NotionClient:
        kwargs.setdefault("sleep", lambda _s: None)
        return NotionClient(
            StaticNotionCredentials(FAKE_TOKEN),
            transport=self.transport(),
            **kwargs,
        )

    def set_children(self, block_id: str, *pages: list[dict[str, Any]]) -> None:
        """Each positional argument is one page of results, in order."""
        self.children[block_id] = list(pages)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for prefix, handler in self.routes.items():
            if path.startswith(prefix):
                return handler(request)

        if path == "/v1/users/me":
            return httpx.Response(
                200,
                json={
                    "object": "user",
                    "id": "bot-1",
                    "name": "Sai",
                    "bot": {"workspace_id": "ws-77", "workspace_name": "Wade's Notion"},
                },
            )
        if path.startswith("/v1/pages/"):
            return httpx.Response(200, json=self.page)
        if path.startswith("/v1/blocks/") and path.endswith("/children"):
            block_id = path[len("/v1/blocks/") : -len("/children")]
            pages = self.children.get(block_id, [[]])
            cursor = request.url.params.get("start_cursor")
            index = int(cursor) if cursor else 0
            index = min(index, len(pages) - 1)
            has_more = index + 1 < len(pages)
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "results": pages[index],
                    "has_more": has_more,
                    "next_cursor": str(index + 1) if has_more else None,
                },
            )
        return httpx.Response(404, json={"code": "object_not_found", "message": "not found"})


@pytest.fixture()
def fake() -> FakeNotion:
    return FakeNotion()


@pytest.fixture()
def adapter(fake: FakeNotion, tmp_path: Path) -> NotionAdapter:
    return NotionAdapter(
        fake.client(),
        owner=UniverseRef.default(),
        cache_dir=tmp_path / "cache",
        staging_root=tmp_path / "staging",
    )


# =====================================================================
# 1. Authentication / config
# =====================================================================


def test_a_missing_token_is_actionable_not_a_crash(fake: FakeNotion) -> None:
    client = NotionClient(StaticNotionCredentials(None), transport=fake.transport())
    assert not client.configured()
    with pytest.raises(NotionTokenMissing) as exc:
        client.whoami()
    assert "my-integrations" in exc.value.hint


def test_b_credentials_are_behind_a_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    """Local env today, per-user OAuth later — without touching the client."""
    creds = EnvNotionCredentials("NOTION_TOKEN_TEST_ONLY")
    monkeypatch.delenv("NOTION_TOKEN_TEST_ONLY", raising=False)
    assert creds.token() is None
    monkeypatch.setenv("NOTION_TOKEN_TEST_ONLY", FAKE_TOKEN)
    assert creds.token() == FAKE_TOKEN
    assert "NOTION_TOKEN_TEST_ONLY" in creds.describe()
    assert FAKE_TOKEN not in creds.describe()


def test_c_the_token_never_leaves_the_authorization_header(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    """The single most important assertion in this file."""
    fake.set_children(PAGE_ID, [block("paragraph", rich_text=rt("secret-adjacent text"))])
    result = adapter.import_page(PAGE_ID)

    serialized = json.dumps(result.envelope.model_dump(mode="json"), ensure_ascii=False)
    assert FAKE_TOKEN not in serialized
    assert FAKE_TOKEN not in json.dumps(result.summary(), ensure_ascii=False, default=str)
    assert FAKE_TOKEN not in result.content_path.read_text(encoding="utf-8")

    staged = Path(result.run.artifact_dir)
    for file in staged.rglob("*"):
        if file.is_file():
            assert FAKE_TOKEN not in file.read_text(encoding="utf-8", errors="ignore"), file

    # It was, of course, sent — in the header and nowhere else.
    assert any(r.headers.get("Authorization") == f"Bearer {FAKE_TOKEN}" for r in fake.requests)


# =====================================================================
# 2. URL parsing
# =====================================================================


@pytest.mark.parametrize(
    "value",
    [
        f"https://www.notion.so/Marketing-Strategy-{PAGE_ID_COMPACT}",
        f"https://notion.so/{PAGE_ID_COMPACT}",
        f"https://wade.notion.site/Some-Page-{PAGE_ID_COMPACT}",
        f"https://www.notion.so/workspace/{PAGE_ID_COMPACT}?v=abc&pvs=4",
        # LIVING-002A-LIVE-001: app.notion.com is where Notion puts internal
        # pages now. The live smoke failed on exactly this shape.
        f"https://app.notion.com/p/wadezhu/EMBA-{PAGE_ID_COMPACT}",
        f"https://app.notion.com/p/wadezhu/{PAGE_ID_COMPACT}",
        f"https://app.notion.com/p/wadezhu/EMBA-{PAGE_ID}",
        f"https://app.notion.com/p/wadezhu/EMBA-{PAGE_ID_COMPACT}?pvs=4&source=copy_link",
        f"https://app.notion.com/p/wadezhu/EMBA-{PAGE_ID_COMPACT}#block-anchor",
        f"https://app.notion.com/p/wadezhu/EMBA-{PAGE_ID_COMPACT}/",
        PAGE_ID,
        PAGE_ID_COMPACT,
        PAGE_ID.upper(),
    ],
)
def test_d_accepted_page_references(value: str) -> None:
    assert parse_page_ref(value) == PAGE_ID


def test_d2_the_live_url_from_the_smoke_test_parses_exactly() -> None:
    """The real URL that failed, with its real id — not a fixture.

    Asserted against the literal 32-hex string rather than a round trip,
    because the earlier bug produced an id that was well-formed, plausible,
    and wrong.
    """
    live = "https://app.notion.com/p/wadezhu/EMBA-21656cf4ab038077a1edea6744168d7f"
    parsed = parse_page_ref(live)
    assert parsed.replace("-", "") == "21656cf4ab038077a1edea6744168d7f"
    assert parsed == "21656cf4-ab03-8077-a1ed-ea6744168d7f"


def test_d3_a_slug_ending_in_hex_does_not_steal_the_id() -> None:
    """The regression that started this: 'EMBA', 'Cafe' and 'Decade' all end
    in hex characters, and an unanchored search slides the match left onto a
    different page that still looks valid."""
    for slug in ("EMBA", "Cafe", "Decade", "Beef", "ACED", "f"):
        url = f"https://app.notion.com/p/wadezhu/{slug}-{PAGE_ID_COMPACT}"
        assert parse_page_ref(url) == PAGE_ID, slug
    # And with no separator at all between slug and id.
    assert parse_page_ref(f"https://app.notion.com/p/w/Cafe{PAGE_ID_COMPACT}") == PAGE_ID


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "not-a-page",
        "https://evil.example.com/" + PAGE_ID_COMPACT,
        "https://notion.so.attacker.net/" + PAGE_ID_COMPACT,
        "https://www.notion.so/no-id-here",
        "1234",
        # LIVING-002A-LIVE-001: adding app.notion.com must not become a
        # suffix rule. Every one of these ends in something that looks right.
        "https://app.notion.com.attacker.net/p/w/" + PAGE_ID_COMPACT,
        "https://attacker-app.notion.com/p/w/" + PAGE_ID_COMPACT,
        "https://notion.com.evil.example/p/w/" + PAGE_ID_COMPACT,
        "https://appnotion.com/p/w/" + PAGE_ID_COMPACT,
        "https://app.notion.com.evil.example/p/w/" + PAGE_ID_COMPACT,
        "https://notion.site.attacker.net/" + PAGE_ID_COMPACT,
        # Plain notion.com is not a page host in current Notion behaviour, so
        # it was deliberately not added.
        "https://notion.com/p/w/" + PAGE_ID_COMPACT,
        "https://www.notion.com/p/w/" + PAGE_ID_COMPACT,
    ],
)
def test_e_rejected_page_references(value: str) -> None:
    """A pasted link from somewhere else must not decide what gets requested."""
    with pytest.raises(NotionInputError):
        parse_page_ref(value)


def test_e2_the_host_check_is_equality_not_a_suffix() -> None:
    """Stated as a property, so a future 'just make it work' edit that
    switches to endswith("notion.com") fails here rather than in the wild."""
    import sai.connectors.notion.adapter as mod

    # Comment lines are stripped first: the module explains why a suffix rule
    # would be wrong, and a naive scan matches that explanation instead of the
    # code it warns about.
    code = "\n".join(
        line for line in Path(mod.__file__).read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert 'endswith("notion.com")' not in code
    assert 'endswith(".notion.com")' not in code
    assert '"notion.com" in host' not in code
    # The one suffix rule that exists carries a leading dot.
    assert mod._NOTION_HOST_SUFFIX.startswith(".")
    assert all("*" not in h and h.count(".") >= 1 for h in mod._NOTION_HOSTS)


# =====================================================================
# 3. HTTP contract
# =====================================================================


def test_f_every_request_carries_the_api_version(adapter: NotionAdapter, fake: FakeNotion) -> None:
    fake.set_children(PAGE_ID, [block("paragraph", rich_text=rt("hi"))])
    adapter.fetch_page(PAGE_ID)
    assert fake.requests
    for request in fake.requests:
        assert request.headers.get("Notion-Version") == NOTION_VERSION == "2026-03-11"
        assert request.headers.get("Authorization", "").startswith("Bearer ")


def test_g_the_client_cannot_call_a_write_endpoint(fake: FakeNotion) -> None:
    """Read-only is an allow-list, not an absence of calls."""
    client = fake.client()
    for method, path in [
        ("POST", "/pages"),
        ("PATCH", f"/pages/{PAGE_ID}"),
        ("DELETE", f"/blocks/{PAGE_ID}"),
        ("PATCH", f"/blocks/{PAGE_ID}/children"),
        ("POST", "/comments"),
        ("POST", f"/databases/{PAGE_ID}"),
    ]:
        with pytest.raises(NotionWriteForbidden):
            client._request(method, path)
    assert not fake.requests, "a forbidden call must not reach the network"


def test_h_no_write_method_exists_on_the_client() -> None:
    forbidden = ("create", "update", "patch", "delete", "archive", "append", "comment")
    for name in dir(NotionClient):
        if name.startswith("_"):
            continue
        assert not any(word in name.lower() for word in forbidden), name


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, NotionUnauthorized),
        (403, NotionForbidden),
        (404, NotionNotFound),
        (400, NotionResponseError),
    ],
)
def test_i_http_errors_map_to_distinguishable_types(
    fake: FakeNotion, status: int, expected: type
) -> None:
    fake.routes["/v1/pages/"] = lambda _r: httpx.Response(
        status, json={"code": "x", "message": "nope"}
    )
    with pytest.raises(expected):
        fake.client().retrieve_page(PAGE_ID)


def test_j_permission_failure_never_reads_as_emptiness(fake: FakeNotion) -> None:
    """403 must not become 'your Notion is empty'. Trust depends on this."""
    fake.routes["/v1/pages/"] = lambda _r: httpx.Response(
        403, json={"code": "restricted_resource", "message": "no access"}
    )
    with pytest.raises(NotionForbidden) as exc:
        fake.client().retrieve_page(PAGE_ID)
    assert "shared with the integration" in exc.value.hint
    assert exc.value.code == "forbidden"
    assert not isinstance(exc.value, NotionNotFound)


def test_k_timeout_is_retried_then_reported(fake: FakeNotion) -> None:
    calls = {"n": 0}

    def timeout(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.TimeoutException("too slow")

    fake.routes["/v1/pages/"] = timeout
    with pytest.raises(NotionTransportError):
        fake.client(max_retries=2).retrieve_page(PAGE_ID)
    assert calls["n"] == 3, "one attempt plus two bounded retries"


def test_l_rate_limit_honours_retry_after_and_is_bounded(fake: FakeNotion) -> None:
    slept: list[float] = []
    calls = {"n": 0}

    def limited(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "2"}, json={"code": "rate_limited"})

    fake.routes["/v1/pages/"] = limited
    client = NotionClient(
        StaticNotionCredentials(FAKE_TOKEN),
        transport=fake.transport(),
        max_retries=2,
        sleep=slept.append,
    )
    with pytest.raises(NotionRateLimited):
        client.retrieve_page(PAGE_ID)
    assert calls["n"] == 3, "bounded — never an infinite loop"
    assert slept == [2.0, 2.0], "Retry-After was honoured"


def test_m_rate_limit_recovers_when_the_retry_succeeds(fake: FakeNotion) -> None:
    calls = {"n": 0}

    def flaky(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json=fake.page)

    fake.routes["/v1/pages/"] = flaky
    assert fake.client().retrieve_page(PAGE_ID)["id"] == PAGE_ID


def test_n_a_non_json_response_is_not_silently_empty(fake: FakeNotion) -> None:
    fake.routes["/v1/pages/"] = lambda _r: httpx.Response(200, text="<html>proxy error</html>")
    with pytest.raises(NotionResponseError):
        fake.client().retrieve_page(PAGE_ID)


# =====================================================================
# 4. Pagination and traversal
# =====================================================================


def test_o_block_children_beyond_the_first_page_are_read(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    """The classic Notion bug: stopping at 100 does not fail, it silently
    imports part of a page and calls it the page."""
    fake.set_children(
        PAGE_ID,
        [block("paragraph", id="p1", rich_text=rt("first page of results"))],
        [block("paragraph", id="p2", rich_text=rt("second page of results"))],
        [block("paragraph", id="p3", rich_text=rt("third page of results"))],
    )
    fetched = adapter.fetch_page(PAGE_ID)
    assert "first page of results" in fetched.markdown
    assert "second page of results" in fetched.markdown
    assert "third page of results" in fetched.markdown
    assert fetched.block_count == 3


def test_p_nested_blocks_are_followed(adapter: NotionAdapter, fake: FakeNotion) -> None:
    fake.set_children(
        PAGE_ID, [block("toggle", id="t1", has_children=True, rich_text=rt("Outer"))]
    )
    fake.set_children(
        "t1", [block("bulleted_list_item", id="t1c", has_children=True, rich_text=rt("Inner"))]
    )
    fake.set_children("t1c", [block("paragraph", id="deep", rich_text=rt("Deepest"))])

    fetched = adapter.fetch_page(PAGE_ID)
    assert "Outer" in fetched.markdown
    assert "Inner" in fetched.markdown
    assert "Deepest" in fetched.markdown


def test_q_depth_is_capped_and_says_so(fake: FakeNotion, tmp_path: Path) -> None:
    # A block whose child is itself: unbounded depth without a guard.
    fake.set_children(PAGE_ID, [block("toggle", id="loop", has_children=True, rich_text=rt("L0"))])
    fake.set_children(
        "loop", [block("toggle", id="loop2", has_children=True, rich_text=rt("L1"))]
    )
    fake.set_children(
        "loop2", [block("toggle", id="loop3", has_children=True, rich_text=rt("L2"))]
    )
    fake.set_children("loop3", [block("paragraph", id="x", rich_text=rt("L3"))])

    adapter = NotionAdapter(
        fake.client(), cache_dir=tmp_path / "c", staging_root=tmp_path / "s", max_depth=2
    )
    fetched = adapter.fetch_page(PAGE_ID)
    assert "L3" not in fetched.markdown
    assert any("depth" in w for w in fetched.warnings)


def test_r_a_block_cycle_terminates(fake: FakeNotion, tmp_path: Path) -> None:
    """Synced blocks can genuinely point back at an ancestor."""
    fake.set_children(PAGE_ID, [block("toggle", id="a", has_children=True, rich_text=rt("A"))])
    fake.set_children("a", [block("toggle", id="a", has_children=True, rich_text=rt("A again"))])

    adapter = NotionAdapter(fake.client(), cache_dir=tmp_path / "c", staging_root=tmp_path / "s")
    fetched = adapter.fetch_page(PAGE_ID)  # must return, not hang
    assert "A" in fetched.markdown


def test_s_total_block_budget_is_reported_not_hidden(fake: FakeNotion, tmp_path: Path) -> None:
    fake.set_children(
        PAGE_ID, [block("paragraph", id=f"p{i}", rich_text=rt(f"line {i}")) for i in range(10)]
    )
    adapter = NotionAdapter(
        fake.client(), cache_dir=tmp_path / "c", staging_root=tmp_path / "s", max_blocks=4
    )
    fetched = adapter.fetch_page(PAGE_ID)
    assert fetched.truncated
    assert any("blocks" in w for w in fetched.warnings)


def test_t_child_pages_are_referenced_not_crawled(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    """A surprise recursive workspace import is the thing §4 forbids."""
    fake.set_children(
        PAGE_ID,
        [block("child_page", id="cp1", has_children=True, title="Some Other Page")],
    )
    fake.set_children("cp1", [block("paragraph", id="deep", rich_text=rt("SHOULD NOT APPEAR"))])

    fetched = adapter.fetch_page(PAGE_ID)
    assert "Some Other Page" in fetched.markdown
    assert "SHOULD NOT APPEAR" not in fetched.markdown
    assert not any("/blocks/cp1/" in str(r.url) for r in fake.requests)


# =====================================================================
# 5. Normalization
# =====================================================================


def test_u_rich_text_uses_plain_text_and_ignores_styling() -> None:
    spans = [
        {"plain_text": "Bold ", "annotations": {"bold": True}},
        {"plain_text": "and highlighted", "annotations": {"color": "yellow_background"}},
    ]
    assert rich_text_to_plain(spans) == "Bold and highlighted"
    assert rich_text_to_plain(None) == ""
    assert rich_text_to_plain([]) == ""


def test_v_common_blocks_render_readably() -> None:
    blocks = [
        block("heading_1", id="h1", rich_text=rt("Marketing Strategy")),
        block("heading_2", id="h2", rich_text=rt("Positioning")),
        block("paragraph", id="p", rich_text=rt("The product should be first.")),
        block("bulleted_list_item", id="b1", rich_text=rt("point one")),
        block("bulleted_list_item", id="b2", rich_text=rt("point two")),
        block("numbered_list_item", id="n1", rich_text=rt("step one")),
        block("numbered_list_item", id="n2", rich_text=rt("step two")),
        block("to_do", id="t1", rich_text=rt("done thing"), checked=True),
        block("to_do", id="t2", rich_text=rt("open thing"), checked=False),
        block("quote", id="q", rich_text=rt("important quote")),
        block("callout", id="c", rich_text=rt("watch out"), icon={"emoji": "⚠️"}),
        block("code", id="code", rich_text=rt("print('hi')"), language="python"),
        block("divider", id="d"),
    ]
    text = blocks_to_text(blocks)
    assert "# Marketing Strategy" in text
    assert "## Positioning" in text
    assert "- point one" in text and "- point two" in text
    assert "1. step one" in text and "2. step two" in text
    assert "- [x] done thing" in text and "- [ ] open thing" in text
    assert "> important quote" in text
    assert "⚠️ watch out" in text
    assert "```python" in text and "print('hi')" in text
    assert "---" in text


def test_w_an_unsupported_block_is_marked_not_dropped() -> None:
    """Silently losing content is what makes an import untrustworthy, and it
    is invisible exactly when the page matters."""
    text = blocks_to_text([block("some_future_block_type", id="x")])
    assert "unsupported block: some_future_block_type" in text


def test_x_the_title_is_found_by_type_not_by_key() -> None:
    """Notion lets the title property be called anything, in any language."""
    assert page_title(notion_page()) == "Marketing Strategy"
    assert page_title({"properties": {"Name": {"type": "title", "title": rt("English")}}}) == "English"
    assert page_title({"properties": {}}) == "Untitled"
    assert page_title({}) == "Untitled"


def test_y_markdown_leads_with_the_title() -> None:
    md = page_to_markdown(notion_page(), [block("paragraph", rich_text=rt("body"))])
    assert md.startswith("# Marketing Strategy")
    assert "body" in md


def test_z_cjk_content_survives_normalization(adapter: NotionAdapter, fake: FakeNotion) -> None:
    """REALUSE-CORR-003 made Chinese retrievable; the connector must not undo it."""
    fake.page = notion_page(
        properties={"名稱": {"type": "title", "title": rt("投資筆記：現金流優先")}}
    )
    fake.set_children(
        PAGE_ID, [block("paragraph", id="p", rich_text=rt("我只投資能在 18 個月內產生正現金流的標的。"))]
    )
    result = adapter.import_page(PAGE_ID)
    assert "投資筆記" in result.envelope.title
    assert "現金流" in result.content_path.read_text(encoding="utf-8")
    assert result.run.segment_count >= 1


# =====================================================================
# 6. SourceEnvelope mapping
# =====================================================================


def test_aa_envelope_carries_provider_identity_and_ownership(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    fetched = adapter.fetch_page(PAGE_ID)
    env = adapter.to_envelope(fetched)

    assert env.provider is SourceProvider.NOTION
    assert env.external_id == PAGE_ID
    assert env.external_ref() == f"notion:{PAGE_ID}"
    assert env.external_scope == "ws-77"
    assert env.owner.matches(UniverseRef.default())
    assert env.uri and env.uri.startswith("https://www.notion.so/")

    prov = env.provenance()
    assert prov["provider"] == "NOTION"
    assert prov["universe_id"] == UniverseRef.default().universe_id


def test_ab_notion_detail_stays_in_metadata(adapter: NotionAdapter, fake: FakeNotion) -> None:
    """SourceEnvelope must not have grown a notion_* field."""
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    env = adapter.to_envelope(adapter.fetch_page(PAGE_ID))

    from sai.cognition.source import SourceEnvelope

    assert not any("notion" in f.lower() for f in SourceEnvelope.model_fields)
    assert env.metadata["notion_api_version"] == "2026-03-11"
    # 2026-03-11: a page's parent can be a data source rather than a database.
    assert env.metadata["notion_parent"] == "data_source:ds-abc"
    assert env.metadata["notion_last_edited_time"] == "2026-03-05T12:30:00.000Z"


def test_ac_a_scope_lookup_failure_does_not_stop_an_import(
    fake: FakeNotion, tmp_path: Path
) -> None:
    """external_scope is provenance detail, not content."""
    fake.routes["/v1/users/me"] = lambda _r: httpx.Response(403, json={"code": "restricted"})
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    adapter = NotionAdapter(fake.client(), cache_dir=tmp_path / "c", staging_root=tmp_path / "s")
    env = adapter.to_envelope(adapter.fetch_page(PAGE_ID))
    assert env.external_scope is None
    assert env.external_id == PAGE_ID


# =====================================================================
# 7. Ingestion into STAGING
# =====================================================================


def test_ad_a_notion_page_reaches_staging(adapter: NotionAdapter, fake: FakeNotion) -> None:
    fake.set_children(
        PAGE_ID,
        [
            block("heading_2", id="h", rich_text=rt("Positioning")),
            block("paragraph", id="p", rich_text=rt("The product should be first.")),
        ],
    )
    result = adapter.import_page(PAGE_ID)

    assert result.run.status.value == "STAGED"
    assert result.run.staging_scope.kind.value == "staging"
    assert result.run.segment_count >= 1
    assert Path(result.run.staged_bundle_path).is_file()

    import yaml

    bundle = yaml.safe_load(Path(result.run.staged_bundle_path).read_text(encoding="utf-8"))
    assert bundle["scope"]["kind"] == "staging"
    source = bundle["sources"][0]
    assert source["metadata"]["source_envelope"]["external_ref"] == f"notion:{PAGE_ID}"
    assert bundle["concepts"] == [] and "claims" not in bundle


def test_ae_import_never_activates(adapter: NotionAdapter, fake: FakeNotion, tmp_path: Path) -> None:
    """Importing a page does not make its content trusted or live."""
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    result = adapter.import_page(PAGE_ID)

    assert result.run.requested_destination_scope.kind.value == "workspace"
    assert result.run.staging_scope.kind.value == "staging"
    workspace_root = tmp_path / "knowledge" / "workspace"
    assert not workspace_root.exists(), "nothing may be written into an active scope"


def test_af_import_creates_no_knowledge_candidates(
    adapter: NotionAdapter, fake: FakeNotion, tmp_path: Path
) -> None:
    """Extraction is LIVING-003. This ticket builds the food pipe only."""
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    adapter.import_page(PAGE_ID)
    assert not (tmp_path / "cognition").exists()

    import sai.connectors.notion.adapter as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    for banned in ("propose_concept", "propose_relation", "record_growth", "CognitivePlane"):
        assert banned not in source, f"the connector must not reach {banned}"


# =====================================================================
# 8. Stable identity and re-import
# =====================================================================


def test_ag_the_same_page_keeps_one_external_identity(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("v1"))])
    first = adapter.import_page(PAGE_ID)
    second = adapter.import_page(f"https://www.notion.so/Title-{PAGE_ID_COMPACT}")

    assert first.envelope.envelope_id == second.envelope.envelope_id
    assert first.envelope.external_ref() == second.envelope.external_ref()
    assert second.reimport_of == first.run.run_id
    assert second.unchanged, "identical content must be recognisable as unchanged"
    # Unchanged means nothing was staged — not a second copy of the same page,
    # and not a crash about colliding run ids.
    assert second.run is None
    assert second.summary()["status"] == "UNCHANGED"
    assert second.summary()["run_id"] == first.run.run_id
    staged_runs = list((adapter.staging_root).iterdir())
    assert len(staged_runs) == 1, f"a no-change import must stage nothing: {staged_runs}"


def test_ah_an_edited_page_is_a_new_version_not_a_new_lineage(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("original text"))])
    first = adapter.import_page(PAGE_ID)

    fake.page = notion_page(last_edited_time="2026-04-09T09:00:00.000Z")
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("revised text"))])
    second = adapter.import_page(PAGE_ID)

    assert second.envelope.external_id == first.envelope.external_id
    assert second.run.run_id != first.run.run_id, "a new ingestion run per version"
    assert second.run.content_hash != first.run.content_hash
    assert not second.unchanged
    assert second.reimport_of == first.run.run_id
    assert (
        second.envelope.metadata["notion_last_edited_time"]
        != first.envelope.metadata["notion_last_edited_time"]
    )


def test_ai_the_fetched_text_is_inspectable_on_disk(
    adapter: NotionAdapter, fake: FakeNotion
) -> None:
    """A person must be able to open the file and see exactly what Sai read."""
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("exact words"))])
    result = adapter.import_page(PAGE_ID)
    assert result.content_path.name == f"{PAGE_ID}.md"
    assert "exact words" in result.content_path.read_text(encoding="utf-8")


# =====================================================================
# 9. Data source awareness (architecture only — import deferred)
# =====================================================================


def test_aj_a_database_is_a_container_of_data_sources(fake: FakeNotion) -> None:
    """2026-03-11: `database.properties` is NOT the schema location."""
    fake.routes["/v1/databases/"] = lambda _r: httpx.Response(
        200,
        json={
            "object": "database",
            "id": "db-1",
            "title": rt("Reading List"),
            "data_sources": [{"id": "ds-abc", "name": "Books"}, {"id": "ds-def", "name": "Papers"}],
        },
    )
    database = fake.client().retrieve_database("db-1")
    sources = NotionClient.data_sources_of(database)
    assert [d["id"] for d in sources] == ["ds-abc", "ds-def"]
    assert NotionClient.data_sources_of({}) == [], "absence is an answer, not a crash"


def test_ak_the_connector_makes_no_legacy_database_schema_assumption() -> None:
    import sai.connectors.notion.adapter as adapter_mod
    import sai.connectors.notion.client as client_mod

    for mod in (adapter_mod, client_mod):
        source = Path(mod.__file__).read_text(encoding="utf-8")
        assert 'database["properties"]' not in source
        assert 'database.get("properties")' not in source


# =====================================================================
# 10. LIVING-001 stays intact
# =====================================================================


def test_al_cognitive_plane_is_unchanged() -> None:
    assert len(CAPABILITIES) == 6
    assert CognitivePlane.describe() == sorted(CAPABILITIES)


def test_am_growth_delta_is_still_system_derived() -> None:
    """A model must not be able to submit `record_growth(+20 concepts)`."""
    import inspect

    params = inspect.signature(CognitivePlane.record_growth).parameters
    assert set(params) == {"self", "summary"}
    assert "delta" not in params
    assert "concepts_added" not in params


def test_an_a_notion_import_cannot_target_another_universe(
    fake: FakeNotion, tmp_path: Path
) -> None:
    """Ownership comes from the adapter's bound ref, never from Notion."""
    other = UniverseRef.for_workspace("workspace.someone-else")
    fake.set_children(PAGE_ID, [block("paragraph", id="p", rich_text=rt("body"))])
    adapter = NotionAdapter(
        fake.client(), owner=other, cache_dir=tmp_path / "c", staging_root=tmp_path / "s"
    )
    result = adapter.import_page(PAGE_ID)
    assert result.envelope.owner.matches(other)
    assert result.run.requested_destination_scope.id == "workspace.someone-else"

    # And a page claiming to belong elsewhere changes nothing.
    fake.page = notion_page(workspace_id="someone-elses-workspace", owner_id="attacker")
    again = NotionAdapter(
        fake.client(), cache_dir=tmp_path / "c2", staging_root=tmp_path / "s2"
    ).import_page(PAGE_ID)
    assert again.envelope.owner.matches(UniverseRef.default())
