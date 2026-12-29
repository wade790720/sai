"""Right after a start Sai does not know yet whether the local model answers. What needs a model then waits for the
model check instead of saying that there is none. Fake providers only; no model is called."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.auto_growth import NEW
from sai.knowledge.auto_growth import route as standing_route
from sai.knowledge.library_reorg import ReorgError
from sai.models import model_sweep
from sai.models.model_sweep import ModelSweep
from sai.models.provider_chain import LIBRARY_ROUTE, answer_route, library_call
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_jobs import FakeRouter, _job, _setup

pytestmark = pytest.mark.quick

LOCAL = "local_openai_compatible"
server = ag.server  # the runtime fixture of test_auto_growth


class Engine:
    """A provider whose answers wait for `gate`."""

    def __init__(self, name: str, *, up: bool = True, fails: str | None = None) -> None:
        self.name, self.model, self.up, self.fails = name, f"{name}-m", up, fails
        self.gate = threading.Event()
        self.gate.set()
        self.prompts: list[str] = []
        self.base_url: str | None = None

    def configured(self) -> bool:
        return True

    def available(self) -> bool:
        return self.up

    def generate_request(self, req: ModelRequest, model: str | None = None, **_kw: Any) -> ModelResponse:
        self.gate.wait(5)
        self.prompts.append(req.prompt)
        if self.fails:
            return ModelResponse("", self.name, self.model, status="error", error="no", error_code=self.fails)
        return ModelResponse(f"{self.name} answers", self.name, self.model)


class Started:
    """A router as the runtime has it right after a start: the model check runs and `local` has not answered yet."""

    def __init__(
        self,
        tmp_path: Path,
        *others: Engine,
        up: bool = True,
        list_models: Callable[[str, Any], list[str]] = lambda _name, p: [p.model],
    ) -> None:
        self.router = ModelRouter({"providers": {}}, settings=ProviderSettingsStore(tmp_path / "providers.json"))
        self.local = Engine(LOCAL, up=up)
        self.local.base_url = "http://127.0.0.1:1"
        self.local.gate.clear()
        self.router.providers = {"mock": Engine("mock"), LOCAL: self.local, **{e.name: e for e in others}}
        self.sweep: Any = ModelSweep(self.router, list_models)
        self.router.model_sweep = self.sweep
        self.sweep.start()

    def answers_after(self, seconds: float) -> None:
        threading.Timer(seconds, self.local.gate.set).start()


@pytest.fixture
def started(tmp_path: Path) -> Iterator[Started]:
    s = Started(tmp_path)
    yield s
    s.local.gate.set()


def _core(router: ModelRouter) -> SaiCore:
    return SaiCore(router=router, prefer_mock=False, development_mode=False, growth_enabled=False)


def test_a_message_sent_right_after_the_start_is_answered(started: Started) -> None:
    core = _core(started.router)
    started.answers_after(1.5)
    got = core.handle(SaiRequest(input="你好"))
    assert (got.status, got.provider, got.text) == ("ok", LOCAL, f"{LOCAL} answers")
    assert not got.degraded


def test_a_consent_shown_right_after_the_start_names_the_local_model(started: Started) -> None:
    started.answers_after(0.3)
    assert standing_route(started.router, wait=True)[0] == LOCAL


def test_an_organise_run_pressed_right_after_the_start_finds_the_local_model(started: Started) -> None:
    started.router.config["library_leaves_out"] = []
    started.answers_after(0.3)
    assert answer_route(started.router, task_type="library_reorg", capability="FAST")[0] == LOCAL


def test_what_only_shows_a_status_does_not_wait(started: Started) -> None:
    begun = time.monotonic()
    assert started.router.predicted_answer_route() is None
    assert started.router.active_answer_route() is None
    assert started.router.eligible_providers() == ["mock"]
    assert time.monotonic() - begun < 1


def test_the_local_model_does_not_wait_for_slow_lists_of_other_providers(tmp_path: Path) -> None:
    lists = threading.Event()
    clouds = [Engine("openai", up=False), Engine("anthropic", up=False)]

    def list_models(name: str, p: Any) -> list[str]:
        if name != LOCAL:
            lists.wait(5)
        return [p.model]

    s = Started(tmp_path, *clouds, list_models=list_models)
    begun = time.monotonic()
    s.answers_after(0.2)
    got = s.router.generate_request(ModelRequest("q"))
    assert (got.provider, time.monotonic() - begun < 2) == (LOCAL, True)
    lists.set()


def test_a_local_model_that_is_down_is_known_before_slow_lists_of_other_providers(tmp_path: Path) -> None:
    lists = threading.Event()
    s = Started(tmp_path, Engine("openai", up=False), up=False, list_models=lambda _n, _p: [str(lists.wait(5))])
    begun = time.monotonic()
    assert s.router.generate_request(ModelRequest("q")).status == "error"
    assert time.monotonic() - begun < 2
    lists.set()


@pytest.mark.parametrize("why", ["down", "fails"])
def test_with_no_model_the_message_stays_the_same(tmp_path: Path, why: str) -> None:
    before = ModelRouter({"providers": {}}, settings=ProviderSettingsStore(tmp_path / "none.json"))
    before.providers = {"mock": Engine("mock")}
    s = Started(tmp_path, up=why != "down")
    s.local.fails = "INVALID_MODEL"
    s.answers_after(0.1)
    old, new = (_core(r).handle(SaiRequest(input="你好")) for r in (before, s.router))
    assert (new.status, new.errors, new.text) == (old.status, old.errors, old.text)
    assert new.metadata.get("error_code") == old.metadata.get("error_code")
    assert len({answer_route(r, task_type="essence", capability="FAST") for r in (before, s.router)}) == 1


def test_the_wait_ends_when_the_local_model_never_answers(started: Started, monkeypatch: pytest.MonkeyPatch) -> None:
    started.local.gate.set()
    while started.sweep.state()["running"]:
        time.sleep(0.01)
    started.router.health = RouteHealth()
    started.local.gate.clear()
    monkeypatch.setattr(model_sweep, "LOCAL_WAIT_S", 0.4)
    assert started.sweep.start()
    begun = time.monotonic()
    for _ in range(3):  # one limit for all calls of a turn, not one for each
        assert started.router.generate_request(ModelRequest("q")).error_code == "NOT_CONFIGURED"
    assert 0.3 < time.monotonic() - begun < 2


def _cloud_cools_down(tmp_path: Path) -> tuple[Started, Engine]:
    """The cloud provider cools down when the message is sent."""
    cloud = Engine("openai")
    s = Started(tmp_path, cloud)
    while not s.router.health.ever_succeeded("openai"):  # its own check
        time.sleep(0.01)
    cloud.prompts.clear()
    s.router.health.record_failure("openai", cloud.model, code="RATE_LIMITED")
    return s, cloud


def _cloud_opens_as_the_wait_ends(s: Started) -> None:
    def over() -> None:
        s.router.health.clear("openai")
        assert s.router.route_refusal("openai", "openai-m") is None
        s.local.gate.set()

    threading.Timer(0.3, over).start()


@pytest.mark.parametrize("local", ["answers", "fails"])
def test_a_wait_never_moves_the_text_to_a_cloud_model(tmp_path: Path, local: str) -> None:
    """The cloud provider is open again when the wait ends."""
    s, cloud = _cloud_cools_down(tmp_path)
    s.local.fails = "INVALID_MODEL" if local == "fails" else None
    _cloud_opens_as_the_wait_ends(s)
    got = s.router.generate_request(ModelRequest("private"))
    assert (got.status, cloud.prompts) == ("error" if local == "fails" else "ok", [])


def test_an_organise_preview_after_a_wait_names_only_the_local_model(tmp_path: Path) -> None:
    s, _cloud = _cloud_cools_down(tmp_path)
    s.router.config["library_leaves_out"] = []
    _cloud_opens_as_the_wait_ends(s)
    assert answer_route(s.router, task_type="essence", capability="FAST")[0] == LOCAL


def test_library_work_that_waited_keeps_its_text_on_this_computer(tmp_path: Path) -> None:
    """The cloud provider was cooling down and unreachable; both end during the wait."""
    s, cloud = _cloud_cools_down(tmp_path)
    s.router.config["library_leaves_out"] = []
    router: Any = s.router
    router.provider_available = lambda name: router.providers[name].available()  # without its 30 s cache
    cloud.up = False
    threading.Timer(0.15, lambda: setattr(cloud, "up", True)).start()
    _cloud_opens_as_the_wait_ends(s)
    library_call(s.router, ModelRequest("private", capability="FAST"), task_type="essence")
    assert (cloud.prompts, "private" in s.local.prompts) == ([], True)


def test_updating_the_self_portrait_right_after_the_start_finds_the_local_model(started: Started) -> None:
    portrait = _core(started.router).portrait
    started.answers_after(0.3)
    assert portrait.refresh("button", "zh-TW") == {"started": False, "reason": "too_little"}


class Slow(Engine):
    """Answers a check at once and any other prompt after a second."""

    def generate_request(self, req: Any, model: str | None = None, **kw: Any) -> ModelResponse:
        if "ok" not in req.prompt[:16]:
            time.sleep(1)
        return super().generate_request(req, model, **kw)


def _beside_a_service_that_is_down(tmp_path: Path, host: str) -> Started:
    down = Engine("openai", up=False)
    down.base_url = "http://127.0.0.1:9"
    s = Started(tmp_path, down)
    s.local.base_url = host
    s.router.config["library_leaves_out"] = []
    assert s.router.answer_reach(LIBRARY_ROUTE)["egress_hosts"] == ["127.0.0.1"]
    return s


def _comes_up(s: Started) -> None:
    s.local.gate.set()
    s.sweep.wait_for_local(5)


@pytest.mark.parametrize("call", ["any", "essence"])
@pytest.mark.parametrize("host", ["http://127.0.0.1:1", "http://192.0.2.7:1"])
def test_a_wait_never_sends_the_text_to_a_computer_the_screen_did_not_name(
    tmp_path: Path, host: str, call: str
) -> None:
    s = _beside_a_service_that_is_down(tmp_path, host)
    s.answers_after(0.3)
    if call == "any":
        s.router.generate_request(ModelRequest("private"))
    else:
        library_call(s.router, ModelRequest("private"), task_type="essence")
    _comes_up(s)
    assert ("private" in s.local.prompts) == ("127.0.0.1" in host)


def test_a_portrait_goes_only_to_the_services_whose_hosts_the_person_saw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _beside_a_service_that_is_down(tmp_path, "http://192.0.2.7:1")
    portrait = _core(s.router).portrait

    def write(_trigger: str, locale: str, _parts: Any, **_kw: Any) -> None:
        _comes_up(s)  # after the press was accepted
        portrait._call("private", locale, "run")

    monkeypatch.setattr(portrait, "_decide", lambda _trigger: ("write", {}))
    monkeypatch.setattr(portrait, "write", write)
    assert portrait.refresh("button", "zh-TW", ["127.0.0.1"]) == {"started": True}
    portrait.wait()
    assert "private" not in s.local.prompts
    portrait._start("schedule", "zh-TW", {}, lambda: False)  # nobody named a host for this one
    portrait.wait()
    assert "private" in s.local.prompts


@pytest.mark.parametrize("first", ["refuses", "none"])
def test_an_overview_goes_only_to_the_services_whose_hosts_the_person_saw(
    server: Any, tmp_path: Path, first: str
) -> None:
    core, base, _ = server
    [sid] = ag.import_files(base, {"a.html": "SECRETTITLE"})
    other = Slow("openai")
    other.base_url = "http://127.0.0.1:9"
    s = Started(tmp_path, *[other] if first == "refuses" else [])
    s.local.base_url = "http://192.0.2.7:1"
    s.router.config["library_leaves_out"] = []
    if first == "refuses":
        while not s.router.health.ever_succeeded("openai"):
            time.sleep(0.01)
        other.fails = "RATE_LIMITED"
    ag.use(core, s.router)
    seen = http("GET", f"{base}/v1/essence")[1]["reach"]["egress_hosts"]
    assert seen == (["127.0.0.1"] if first == "refuses" else [])
    s.answers_after(0.3)
    out = post(base, "/v1/essence", {"source_ids": [sid], "language": "zh-TW", "egress_hosts": seen})
    _comes_up(s)
    assert not any("SECRETTITLE" in prompt for prompt in s.local.prompts)
    assert out[0] == (200 if first == "refuses" else 409)


def test_a_subscription_that_is_signed_out_does_not_end_the_wait(tmp_path: Path) -> None:
    """The local model is no other service, also when its own check has just ended."""
    s = Started(tmp_path)
    s.local.base_url = "http://192.0.2.7:1"
    _comes_up(s)
    assert s.router.local_came_up()


@pytest.mark.parametrize("other", ["none", "no key", "off"])
def test_the_only_service_is_waited_for_also_on_another_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    cloud = Engine("openai", up=other == "off")
    if other == "no key":
        monkeypatch.setattr(cloud, "configured", lambda: False)
    s = Started(tmp_path, *[] if other == "none" else [cloud])
    if other == "off":
        monkeypatch.setitem(s.router._forced, "openai", False)
    s.local.base_url = "http://192.0.2.7:1"
    s.answers_after(0.3)
    assert s.router.generate_request(ModelRequest("hello")).provider == LOCAL


def test_work_that_leaves_the_local_model_out_does_not_wait_for_it(tmp_path: Path) -> None:
    s, _cloud = _cloud_cools_down(tmp_path)
    begun = time.monotonic()
    assert answer_route(s.router, task_type="library_reorg", capability="FAST") == (None, None)
    assert time.monotonic() - begun < 1
    s.local.gate.set()


def test_text_agreed_for_a_cloud_provider_never_goes_to_the_local_model(tmp_path: Path) -> None:
    s, cloud = _cloud_cools_down(tmp_path)
    s.answers_after(0.2)
    got = s.router.generate_request(ModelRequest("private"), provider="openai", only_providers=frozenset({"openai"}))
    s.sweep.wait_for_local()
    assert (got.status, cloud.prompts, "private" in s.local.prompts) == ("error", [], False)


def test_a_privacy_rule_without_the_local_model_does_not_wait(started: Started) -> None:
    started.router.config["privacy_preference"] = {"cloud_only": {"allow": ["openai"]}}
    begun = time.monotonic()
    assert started.router.generate_request(ModelRequest("q"), privacy_requirement="cloud_only").status == "error"
    assert time.monotonic() - begun < 1


def test_the_deadline_of_a_call_ends_the_wait(started: Started) -> None:
    begun = time.monotonic()
    assert started.router.generate_request(ModelRequest("q"), deadline_s=0.3).status == "error"
    assert 0.2 < time.monotonic() - begun < 1.5
    assert started.local.prompts == []


def test_an_answer_after_the_wait_keeps_the_record_of_the_skipped_provider(tmp_path: Path) -> None:
    s, _cloud = _cloud_cools_down(tmp_path)
    s.answers_after(0.2)
    waited = s.router.generate_request(ModelRequest("q")).metadata or {}
    known = s.router.generate_request(ModelRequest("q")).metadata or {}
    assert [(a["provider"], a["outcome"]) for a in waited["attempts"]] == [
        ("openai", "SKIPPED_COOLDOWN"),
        (LOCAL, "SUCCESS"),
    ]
    [switch] = waited["model_switches"]
    assert (switch["provider"], switch["reason"], switch["to_provider"]) == ("openai", "RATE_LIMITED", LOCAL)
    same = ("model_switches", "preferred_provider", "final_provider", "attempted_providers", "degraded")
    assert {k: waited.get(k) for k in same} == {k: known.get(k) for k in same}


@pytest.mark.parametrize("what", ["run", "preview"])
def test_nothing_waits_under_the_lock_of_the_library_jobs(tmp_path: Path, what: str) -> None:
    jobs, reorg, _s, _ids = _setup(tmp_path, FakeRouter())
    _grant, job = _job(jobs, reorg)
    s = Started(tmp_path)
    reorg.router = s.router
    work = threading.Thread(target=jobs.process if what == "run" else jobs.preview, args=[job["id"]][: what == "run"])
    work.start()
    time.sleep(0.3)
    begun = time.monotonic()
    jobs.cancel(job["id"])
    assert time.monotonic() - begun < 1
    s.local.gate.set()
    work.join(10)
    assert not work.is_alive()


def test_the_organise_preview_picks_its_service_once_and_before_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second pick under the lock would wait there when a new model check starts in between."""
    jobs, reorg, _s, _ids = _setup(tmp_path, FakeRouter())
    picks: list[bool] = []

    def free() -> None:
        picks.append(jobs._lock.acquire(timeout=0.1))
        if picks[-1]:
            jobs._lock.release()

    def route() -> tuple[None, None]:
        other = threading.Thread(target=free)
        other.start()
        other.join()
        return None, None

    monkeypatch.setattr(reorg, "route", route)
    jobs.preview()
    assert picks == [True]


def test_turning_on_automatic_growth_does_not_wait_under_its_lock(server: Any, tmp_path: Path) -> None:
    core = server[0]
    s = Started(tmp_path)
    core.router, core.prefer_mock = s.router, False
    begun = time.monotonic()
    with pytest.raises(ReorgError, match="no_model"):
        core.auto_growth.turn_on(
            {"include": NEW}, max_tokens=None, ttl_hours=None, max_cost_usd=None, price_per_mtok_usd=None
        )
    assert time.monotonic() - begun < 1
    s.answers_after(0.2)
    assert core.auto_growth.preview()["provider"] == LOCAL


def test_with_a_cloud_model_that_can_answer_nothing_waits(tmp_path: Path) -> None:
    s = Started(tmp_path, Engine("openai"))
    begun = time.monotonic()
    assert s.router.generate_request(ModelRequest("q")).provider == "openai"
    assert s.router.eligible_providers() == ["openai", "mock"]
    assert (s.router.predicted_answer_route() or {})["provider"] == "openai"
    assert time.monotonic() - begun < 1
    s.local.gate.set()


def test_a_local_model_that_answered_before_the_start_is_asked_at_once(tmp_path: Path) -> None:
    s = Started(tmp_path)
    s.router.health.record_success(LOCAL, s.local.model, 1.0)
    begun = time.monotonic()
    assert s.router.eligible_providers() == [LOCAL, "mock"]
    assert time.monotonic() - begun < 1
    s.local.gate.set()


def test_a_stop_while_it_waits_ends_the_turn_as_stopped(started: Started) -> None:
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    begun = time.monotonic()
    got = started.router.generate_request(ModelRequest("q"), should_stop=stop.is_set)
    assert (got.status, (got.metadata or {}).get("stopped"), started.local.prompts) == ("ok", True, [])
    assert time.monotonic() - begun < 2
