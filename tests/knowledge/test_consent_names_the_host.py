"""Before a person agrees, the host says whether the text leaves this computer. The service's name never does."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest

from sai.attachments.vision import VisionExtractor
from sai.cognition.growth_engine import KnowledgeGrowthEngine
from sai.interfaces.mcp.server import run_tool
from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimError
from sai.models import embedding, model_catalog
from sai.models.provider_keys import control_view
from sai.models.providers.openai import OpenAIProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.runtime import refine
from tests.knowledge import test_auto_growth as ag
from tests.knowledge import test_handbook as hb
from tests.knowledge.test_claim_support_check import _labels, _region_with_claim
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import FakeRouter

server = ag.server  # the runtime fixture of test_auto_growth

LOCAL = "local_openai_compatible"
HERE = ["http://127.0.0.1:11434/v1", "http://localhost:11434/v1", "http://[::1]:11434/v1"]
AWAY = ["http://192.168.1.20:11434/v1", "https://models.example.com/v1", "http://[::1:11434/v1", None]
HOSTS = [(url, True) for url in HERE] + [(url, False) for url in AWAY]


class CheckRouter(FakeRouter):
    """The custom service at `url` answers the claim checks."""

    def __init__(self, url: str | None) -> None:
        super().__init__(_labels("ENTAILED"))
        self.providers = {LOCAL: SimpleNamespace(base_url=url)}


def library_service(core: Any, router: Any, url: str | None, name: str = LOCAL) -> Any:
    """`name` answers the library's calls, at this address."""
    service = router.providers[name]
    service.base_url = url
    core.library_reorg.route = lambda: (name, service.model)
    return service


def get(base: str, path: str) -> dict[str, Any]:
    status, body = http("GET", f"{base}{path}")
    assert status == 200, body
    return body


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_each_library_preview_says_whether_the_text_stays_here(server, url: str | None, local: bool) -> None:
    core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    for name in (LOCAL, "qwen"):  # whatever the service is called
        library_service(core, router, url, name)
        assert get(base, f"/v1/library/sources/{sid}/refine")["preview"]["local"] is local
        assert get(base, "/v1/library/reorganize/preview")["local"] is local


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_the_standing_consent_and_its_grant_say_it_too(server, url: str | None, local: bool) -> None:
    _core, base, router = server
    router.providers["qwen"].base_url = url
    assert ag.shown(base)["preview"]["local"] is local
    ag.turn_on(base)
    assert ag.shown(base)["grant"]["local"] is local


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_the_claim_check_preview_says_it(tmp_path, url: str | None, local: bool) -> None:
    _library, store, region_id = _region_with_claim(tmp_path)
    router = CheckRouter(url)
    assert claim_check.preview(store, router, (LOCAL, "m"), region_id)["local"] is local


def test_a_refine_whose_service_moved_sends_nothing(server) -> None:
    core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    service = library_service(core, router, HERE[0])
    path = f"/v1/library/sources/{sid}/refine"
    shown = get(base, path)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope")}
    service.base_url = AWAY[0]

    unnamed = {k: v for k, v in consent.items() if k != "egress_host"}
    for body in (consent, unnamed):
        assert post(base, path, {"consent": body})[1] == {
            "ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"
        }  # fmt: skip
    assert service.calls == []


def test_an_organise_grant_whose_service_moved_is_not_written(server) -> None:
    core, base, router = server
    ag.import_files(base, {"a.html": "甲"})
    service = library_service(core, router, HERE[0])
    shown = get(base, "/v1/library/reorganize/preview")
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "scope")}
    service.base_url = AWAY[0]

    unnamed = {k: v for k, v in consent.items() if k != "egress_host"}
    for body in (consent, unnamed):
        status, refused = post(base, "/v1/library/grants", {"consent": body, "max_calls": shown["max_calls"]})
        assert (status, refused["error"]) == (409, "consent_mismatch")
    assert service.calls == []


def test_a_claim_check_whose_service_moved_sends_nothing(tmp_path) -> None:
    _library, store, region_id = _region_with_claim(tmp_path)
    router = CheckRouter(HERE[0])
    view = claim_check.preview(store, router, (LOCAL, "m"), region_id)
    consent = {k: view[k] for k in ("purpose", "provider", "egress_host", "models", "scope")}
    router.providers[LOCAL].base_url = AWAY[0]
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, (LOCAL, "m"), {"region_id": region_id, "consent": consent})
    assert (err.value.code, err.value.extra["reason"]) == ("consent_mismatch", "egress_host_changed")
    assert router.requests == []


def test_a_call_that_can_move_on_stays_here_only_when_every_service_does(server) -> None:
    """The short overview, the portrait and a chat turn may be answered by the next service."""
    core, base, router = server
    services = [router.providers[name] for name in ("qwen", LOCAL)]
    for service in services:
        service.base_url = HERE[0]
    reach = get(base, "/v1/essence")["reach"]
    assert reach == {"egress_hosts": ["127.0.0.1", "127.0.0.1"], "local": True}
    route = core.router.predicted_answer_route()
    assert (route["local"], route["external"]) == (True, False)

    services[1].base_url = AWAY[0]
    assert get(base, "/v1/essence")["reach"]["local"] is False
    route = core.router.predicted_answer_route()
    assert (route["provider"], route["local"], route["external"]) == ("qwen", True, True)

    body = {"region_id": "tpc_x", "language": "zh-TW", "egress_hosts": reach["egress_hosts"]}
    assert post(base, "/v1/essence", body) == (
        409, {"ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"}
    )  # fmt: skip
    assert services[0].calls == services[1].calls == []


@pytest.mark.parametrize("url", AWAY)
def test_a_route_whose_host_is_away_or_unknown_is_external(server, url: str | None) -> None:
    core, _base, router = server
    router.providers["qwen"].base_url = url
    route = core.router.predicted_answer_route()
    assert (route["local"], route["external"]) == (False, True)


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_an_image_service_and_a_settings_card_carry_it(server, url: str | None, local: bool) -> None:
    _core, _base, router = server
    router.providers[LOCAL].base_url = url
    host = {True: "127.0.0.1", False: "192.168.1.20"}[local] if url else None
    router.vision_routes = lambda: [{"provider": LOCAL, "model": "m", "egress_host": host, "eligible": True}]
    [route] = VisionExtractor(router).eligible()
    assert route["local"] is local
    cards = {card["id"]: card for card in control_view(router)["providers"]}
    assert cards[LOCAL]["local"] is local


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_what_a_service_wrote_keeps_where_it_was_written(server, url: str | None, local: bool) -> None:
    core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    library_service(core, router, url).reply = json.dumps({"key_points": [], "sections": []})
    path = f"/v1/library/sources/{sid}/refine"
    shown = get(base, path)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope")}
    assert post(base, path, {"consent": consent})[1]["local"] is local
    assert (refine.saved(core.library, sid) or {})["local"] is local


def test_a_result_stored_before_the_host_was_kept_claims_nothing(server) -> None:
    core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    library_service(core, router, HERE[0]).reply = json.dumps({"key_points": [], "sections": []})
    path = f"/v1/library/sources/{sid}/refine"
    shown = get(base, path)["preview"]
    post(base, path, {"consent": {k: shown[k] for k in ("purpose", "provider", "egress_host", "chain", "scope")}})
    for file in core.library.root.rglob("*.jsonl"):
        text = file.read_text(encoding="utf-8")
        if '"pipeline"' in text:
            file.write_text(text.replace('"local": true, ', "").replace('"local":true,', ""), encoding="utf-8")
    old = refine.saved(core.library, sid)
    assert old is not None and old["provider"] == LOCAL and "local" not in old


@pytest.mark.parametrize(("url", "local"), HOSTS)
def test_the_long_overview_and_a_growth_receipt_keep_it_too(server, monkeypatch, url: str | None, local: bool) -> None:
    core, base, router = server
    router.providers["qwen"].base_url = url
    outcomes: list[Any] = []
    grow = KnowledgeGrowthEngine.grow

    def kept(*args: Any, **kwargs: Any) -> Any:
        outcomes.append(grow(*args, **kwargs))
        return outcomes[-1]

    monkeypatch.setattr(KnowledgeGrowthEngine, "grow", kept)
    ag.turn_on(base)
    ag.import_files(base, {"a.html": "甲"})
    ag.drain(core)
    assert [outcome.receipt()["local"] for outcome in outcomes] == [local]

    writer = router.providers["qwen"] = hb.Writer()
    writer.base_url = url
    sids = ag.import_files(base, {"b.html": "乙", "c.html": "丙"}, body=hb.IN_SOURCE)
    hb.made(base, sids)
    assert hb.overview(base, sids)["handbook"]["local"] is local


@pytest.mark.parametrize("url", ["http://[::1:11434/v1", "http://127.0.0.1:port/v1"])
def test_an_address_that_cannot_be_read_breaks_no_route(server, monkeypatch, url: str) -> None:
    _core, base, router = server
    router.providers[LOCAL] = OpenAICompatibleProvider(LOCAL, url, "m")
    monkeypatch.setenv("SAI_RETRIEVAL_BASE_URL", url)
    assert embedding.from_router(ModelRouter()) is None
    for path in ("/v1/essence", "/v1/providers", f"/v1/providers/{LOCAL}/models", "/v1/self/portrait"):
        get(base, path)
    assert router.providers[LOCAL].generate("SECRET").status == "error"


class _Listener(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Seen)
        self.seen: list[bytes] = []


class _Seen(BaseHTTPRequestHandler):
    """Keeps what it is sent. It answers no request the way a model does."""

    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        assert isinstance(self.server, _Listener)
        self.server.seen.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def listeners(monkeypatch) -> Iterator[tuple[_Listener, _Listener]]:
    """(a server on this computer, the proxy that the environment names)."""
    pair = [_Listener() for _ in range(2)]
    for each in pair:
        threading.Thread(target=each.serve_forever, daemon=True).start()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{pair[1].server_address[1]}")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    yield pair[0], pair[1]
    for each in pair:
        each.shutdown()
        each.server_close()


def _custom(url: str) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(LOCAL, url, "m", timeout=5)


def _check(url: str) -> None:
    router = ModelRouter()
    router.providers = {LOCAL: _custom(url)}
    router.check_route(LOCAL)


#: Each way Sai calls a service that a person can put on this computer.
CALLS: dict[str, Any] = {
    "plain": lambda url: _custom(url).generate("SECRET"),
    "streamed": lambda url: _custom(url).generate("SECRET", on_chunk=lambda _text: None),
    "available": lambda url: _custom(url).available(),
    "the check": _check,
    "openai": lambda url: OpenAIProvider(api_key="k", base_url=url).generate("SECRET"),
    "model list": lambda url: model_catalog.ModelCatalog().view(LOCAL, _custom(url), []),
}


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_a_request_to_this_computer_never_goes_through_a_proxy(listeners, call: str, host: str) -> None:
    here, proxy = listeners
    CALLS[call](f"http://{host}:{here.server_address[1]}/v1")
    assert here.seen and proxy.seen == []


@pytest.mark.parametrize("call", CALLS)
def test_a_request_to_another_computer_keeps_the_proxy(listeners, call: str) -> None:
    here, proxy = listeners
    CALLS[call]("http://models.example.com/v1")
    assert proxy.seen and here.seen == []


def test_an_outside_tool_asks_sai_without_a_proxy(listeners, monkeypatch) -> None:
    here, proxy = listeners
    monkeypatch.setenv("SAI_RUNTIME_URL", f"http://127.0.0.1:{here.server_address[1]}")
    run_tool("search_knowledge", {"q": "SECRET"})
    assert here.seen and proxy.seen == []


def test_a_portrait_press_whose_service_moved_sends_nothing(server, monkeypatch) -> None:
    core, base, router = server
    monkeypatch.setattr(core, "prefer_mock", False)
    core.personal_context.create(category="VALUE", title="沉澱", content="需要時間", workspace_id=core.workspace_id)
    services = [router.providers[name] for name in ("qwen", LOCAL)]
    for service in services:
        service.base_url = HERE[0]
    shown = get(base, "/v1/self/portrait")["egress_hosts"]
    assert shown == ["127.0.0.1", "127.0.0.1"]
    services[1].base_url = AWAY[0]

    path = "/v1/self/portrait/refresh"
    for named in ({"egress_hosts": shown}, {}):
        assert post(base, path, {"trigger": "button", "locale": "zh-TW", **named}) == (
            409, {"ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"}
        )  # fmt: skip
    assert services[0].calls == services[1].calls == []

    now = get(base, "/v1/self/portrait")["egress_hosts"]
    assert post(base, path, {"trigger": "button", "locale": "zh-TW", "egress_hosts": now})[0] == 202
    core.portrait.wait()
    assert services[0].calls and services[1].calls == []
