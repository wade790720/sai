"""A service that returns an empty answer to the claim check: the check gets labels where thinking was the cause, and
otherwise the next press names the next service of the Settings order. Made-up answers; no model is called."""

from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimError
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.providers import openai_compatible
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.models.schema import Capability, ModelRequest
from tests.knowledge.test_claim_store_library import _get, _post, _serve
from tests.knowledge.test_claim_support_check import _consent, _labels, _region_with_claim

NEMOTRON = "nvidia/nemotron-3.5-lightning-30b-a3b"
MODELS = {"nvidia": NEMOTRON, "groq": "groq-a", "cerebras": "cerebras-a"}
ORDER = list(MODELS)


def _completion(content: str, tokens: int, finish: str = "stop") -> SimpleNamespace:
    body = {
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {
            "prompt_tokens": 600,
            "completion_tokens": tokens,
            "completion_tokens_details": {"reasoning_tokens": tokens if finish == "length" else 0},
        },
    }
    return SimpleNamespace(status_code=200, text="", headers={}, json=lambda: body)


class Services:
    """The three services behind one fake HTTP client. A service in `silent` only ever returns an empty answer;
    nemotron with thinking on uses its whole output limit on reasoning, as NVIDIA documents."""

    def __init__(self, *silent: str) -> None:
        self.silent = set(silent)
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def client(self, _url: object = None, **_kw: Any) -> Any:
        return self

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def get(self, _url: str, **_kw: Any) -> SimpleNamespace:
        return SimpleNamespace(status_code=200)

    def post(self, url: str, headers: Any = None, json: Any = None) -> SimpleNamespace:
        name = url.split("//")[1].split(".")[0]
        self.sent.append((name, dict(json)))
        thinks = name == "nvidia" and json.get("chat_template_kwargs") != {"enable_thinking": False}
        if thinks or name in self.silent:
            return _completion("", json["max_tokens"], "length")
        system, user = (m["content"] for m in json["messages"])
        return _completion(_labels("ENTAILED")(SimpleNamespace(system=system, prompt=user)), 40)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    def make(*silent: str) -> SimpleNamespace:
        services = Services(*silent)
        monkeypatch.setattr(openai_compatible, "http_client", services.client)
        router = ModelRouter({"providers": {}, "privacy_preference": {"balanced": {"allow": ORDER}}})
        router.providers = {
            n: OpenAICompatibleProvider(name=n, base_url=f"https://{n}.invalid/v1", model=m, api_key="test")
            for n, m in MODELS.items()
        }
        router.settings.update_chain(order=ORDER, fallback=dict.fromkeys(ORDER, True))
        library, store, region_id = _region_with_claim(tmp_path)
        reorg = LibraryReorg(library)
        reorg.router = router
        return SimpleNamespace(
            services=services, router=router, library=library, store=store, region_id=region_id, reorg=reorg
        )

    return make


def _named(s: SimpleNamespace) -> dict[str, Any]:
    return claim_check.preview(s.store, s.router, claim_check.route(s.store, s.reorg, s.region_id), s.region_id)


def _press(s: SimpleNamespace, consent: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """One check under the consent its preview shows. Returns the stored result."""
    body = {"region_id": s.region_id, "consent": consent or _consent(_named(s))}
    try:
        claim_check.run(s.store, s.router, claim_check.route(s.store, s.reorg, s.region_id), body)
    except ClaimError as exc:
        if exc.code != "model_failed":
            raise
    return claim_check.last(s.store, s.region_id)


def test_nemotron_labels_the_claims_because_thinking_is_off(setup):
    s = setup()
    assert _named(s)["provider"] == "nvidia"
    kept = _press(s)
    assert (kept["provider"], kept["labelled"], kept["error"], kept["not_checked"]) == ("nvidia", 1, None, 0)
    assert [name for name, _ in s.services.sent] == ["nvidia"]


def test_after_empty_answers_the_next_press_names_the_next_service_first(setup):
    s = setup("nvidia", "groq")
    old = _consent(_named(s))
    kept = _press(s)
    assert (kept["error"], kept["labelled"], kept["not_checked"]) == ("EMPTY_ANSWER", 0, 1)
    assert [name for name, _ in s.services.sent] == ["nvidia"], "nothing goes to a service the person did not see"

    assert _named(s)["provider"] == "groq"
    with pytest.raises(ClaimError) as err:
        _press(s, old)
    assert (err.value.code, err.value.extra["reason"]) == ("consent_mismatch", "provider_changed")
    assert len(s.services.sent) == 1

    _press(s)
    assert _named(s)["provider"] == "cerebras"
    assert _press(s)["labelled"] == 1
    assert [name for name, _ in s.services.sent] == ["nvidia", "groq", "cerebras"]
    assert claim_check.route(s.store, s.reorg, s.region_id)[0] == "nvidia", "the Settings order leads again"


def test_when_every_service_was_empty_the_order_starts_again(setup):
    s = setup(*ORDER)
    for name in [*ORDER, *ORDER]:
        assert _named(s)["provider"] == name
        assert _press(s)["error"] == "EMPTY_ANSWER"


def test_another_region_or_another_kind_of_check_keeps_the_first_service(setup):
    s = setup("nvidia")
    _press(s)
    assert claim_check.route(s.store, s.reorg, "dom_other")[0] == "nvidia"
    assert claim_check.route(s.store, s.reorg, s.region_id, "contradictions")[0] == "nvidia"


def test_the_page_shows_the_next_service_and_a_check_sent_from_it_runs(setup, monkeypatch):
    s = setup("nvidia")
    core = SimpleNamespace(
        library=s.library, router=s.router, library_reorg=s.reorg, workspace_id=s.library.workspace_id
    )
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/claims/support-check"
        for name, status in (("nvidia", 502), ("groq", 200)):
            shown = _get(f"{url}?region_id={s.region_id}")[1]["preview"]
            assert shown["provider"] == name
            assert _post(url, {"region_id": s.region_id, "consent": _consent(shown)})[0] == status
            other = _get(f"{base}/v1/claims/contradiction-check?region_id={s.region_id}")[1]["preview"]
            assert other["provider"] == "nvidia", "the other kind of check keeps the first service"
    finally:
        httpd.shutdown()


@pytest.mark.parametrize(
    "row, passed",
    [
        ({"provider": "a", "labelled": 0, "error": "EMPTY_ANSWER"}, ["a"]),  # a row from before SAI-739
        ({"provider": "a", "labelled": 0, "error": "not_json"}, ["a"]),
        ({"provider": "a", "labelled": 2, "error": "EMPTY_ANSWER"}, []),
        ({"provider": "a", "labelled": 0, "error": "NETWORK"}, []),
        ({"provider": "b", "labelled": 0, "error": "NETWORK", "passed_over": ["a"]}, ["a"]),
        ({"provider": "b", "labelled": 0, "error": None, "cancelled": True, "passed_over": ["a"]}, ["a"]),
        ({"provider": "b", "labelled": 0, "error": None, "passed_over": ["a"]}, []),
        ({"provider": "a", "labelled": 0, "error": "EMPTY_ANSWER", "passed_over": ["a", "b"]}, ["a"]),
        (None, []),
    ],
)
def test_which_services_the_next_check_passes_over(row, passed):
    assert claim_check._no_label_from(row) == passed


def _fast(**metadata: Any) -> ModelRequest:
    return ModelRequest(prompt="p", system="s", capability=Capability.FAST.value, max_tokens=9, metadata=metadata)


def _sent(name: str, model: str, request: ModelRequest) -> dict[str, Any]:
    services = Services(name)
    OpenAICompatibleProvider(
        name=name, base_url=f"https://{name}.invalid/v1", model=model, api_key="t"
    ).generate_request(request, http_client_factory=services.client)
    return services.sent[0][1]


def test_only_fast_calls_to_nemotron_at_nvidia_switch_thinking_off_in_the_template():
    off = {"enable_thinking": False}
    sent = _sent("nvidia", NEMOTRON, _fast())
    assert sent["chat_template_kwargs"] == off and "enable_thinking" not in sent
    assert _sent("nvidia", NEMOTRON, _fast(extra_body={"enable_thinking": True}))["chat_template_kwargs"] != off
    general = ModelRequest(prompt="p", capability=Capability.GENERAL.value, max_tokens=9)
    for name, model, request in (
        ("nvidia", NEMOTRON, general),
        ("nvidia", "meta/other-model", _fast()),
        ("groq", NEMOTRON, _fast()),
        ("qwen", "qwen-plus", _fast()),
    ):
        assert "chat_template_kwargs" not in _sent(name, model, request)


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("stream", [False, True])
def test_a_model_that_refuses_the_template_field_is_asked_once_more_without_it(stream, status):
    refusal = json.dumps({"error": {"message": "chat_template_kwargs is not supported"}})
    sent: list[dict[str, Any]] = []

    class Client(Services):
        def _answer(self, body: dict[str, Any]) -> SimpleNamespace:
            sent.append(dict(body))
            if len(sent) > 1:
                return _completion("ok", 3)
            return SimpleNamespace(status_code=status, text=refusal, headers={}, json=lambda: json.loads(refusal))

        def post(self, _url: str, headers: Any = None, json: Any = None) -> SimpleNamespace:
            return self._answer(json)

        def stream(self, _method: str, _url: str, headers: Any = None, json: Any = None) -> Any:
            got = self._answer(json)
            got.read = lambda: None
            return nullcontext(got)

    provider = OpenAICompatibleProvider(
        name="nvidia", base_url="https://nvidia.invalid/v1", model=NEMOTRON, api_key="t"
    )
    on_chunk = {"on_chunk": lambda _piece: None} if stream else {}
    got = provider.generate_request(_fast(), http_client_factory=Client().client, **on_chunk)
    assert (got.status, got.text, got.error) == ("ok", "ok", None)
    assert ["chat_template_kwargs" in body for body in sent] == [True, False]
