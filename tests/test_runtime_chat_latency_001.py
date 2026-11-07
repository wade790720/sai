"""RUNTIME-CHAT-LATENCY-001: a stuck model must not hold a turn for minutes.

The 2026-11-07 incident, replayed offline: a Qwen chain whose first two models
hang until the call timeout and whose third answers at once. A fake clock
stands in for wall time, so a 60 s timeout costs nothing here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import librarian
from sai.runtime.core import SaiCore
from sai.runtime.events import RuntimeEventType
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import SOURCES, WS, build_workspace

PROVIDER_TIMEOUT = 60.0
CHAIN = ["qwen3.5-plus-2026-02-15", "qwen3.5-plus", "qwen-max"]


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


class Stuck:
    """Models in `stuck` never answer: each call costs its whole timeout, then TIMEOUT."""

    name = "qwen"

    def __init__(self, clock: Clock, stuck: set[str]) -> None:
        self.clock, self.stuck = clock, stuck
        self.model, self.timeout = CHAIN[0], PROVIDER_TIMEOUT
        self.librarian_hangs = False  # every model hangs on a Librarian prompt
        self.calls: list[tuple[str, str, float]] = []  # (kind, model, timeout given)

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: Optional[str] = None,
                         timeout: Optional[float] = None) -> ModelResponse:
        m = model or self.model
        wait = self.timeout if timeout is None else timeout
        kind = "librarian" if req.prompt.startswith(librarian.LIBRARIAN_PROMPT_HEAD) else "answer"
        self.calls.append((kind, m, wait))
        if m in self.stuck or (kind == "librarian" and self.librarian_hangs):
            self.clock.t += wait
            return ModelResponse(text="", provider=self.name, model=m, status="error", error="timed out",
                                 error_code="TIMEOUT", latency_ms=wait * 1000)
        self.clock.t += 1.0
        if kind == "librarian":
            return ModelResponse(text='{"related": [], "none": true}', provider=self.name, model=m, latency_ms=1000)
        return ModelResponse(text="你好。[S1]", provider=self.name, model=m, latency_ms=1000)


def make(tmp_path: Path, stuck: set[str], **cfg: Any) -> tuple[SaiCore, Stuck, Clock]:
    clock = Clock()
    config = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": CHAIN[0], "model_chain": {"GENERAL": CHAIN, "FAST": CHAIN}}},
        "routing_rules": {"default": ["qwen", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen"]}},
        **cfg,
    }
    router = ModelRouter(config=config, health=RouteHealth(clock))
    router.clock = clock
    fake = Stuck(clock, stuck)
    router.providers = {"mock": router.providers["mock"], "qwen": fake}
    router.apply_settings()
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", sources=SOURCES))
    core = SaiCore(router=router, prefer_mock=False, development_mode=False, growth_enabled=False,
                   knowledge=store, workspace_id=WS, answer_then_relate=True)
    return core, fake, clock


def turn(core: SaiCore, clock: Clock, text: str = "how do I scale Kubernetes"):
    start = clock.t
    resp = core.handle(SaiRequest(input=text))
    return resp, clock.t - start


def test_repro_the_incident_turn_is_bounded(tmp_path: Path) -> None:
    """Before: answer 120 s of timeouts, then the Librarian waited for the same two models again (240 s)."""
    core, fake, clock = make(tmp_path, {CHAIN[0], CHAIN[1]})
    resp, took = turn(core, clock)
    assert resp.status == "ok" and resp.text
    librarian_calls = [c for c in fake.calls if c[0] == "librarian"]
    assert [m for _, m, _ in librarian_calls] == [CHAIN[2]], librarian_calls
    assert took <= 2 * PROVIDER_TIMEOUT + 5, took


def test_librarian_adds_at_most_its_deadline_and_records_why_it_skipped(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, set())
    fake.librarian_hangs = True
    resp, took = turn(core, clock)
    assert resp.status == "ok" and resp.text
    assert took <= 1.0 + 20.0 + 0.001, took  # the answer's 1 s, then at most the Librarian's 20 s
    rel = resp.metadata["relate"]
    assert rel["ran"] is False and rel["reason"] == "timeout"
    assert all(t <= 20.0 for k, _, t in fake.calls if k == "librarian")


def test_a_timed_out_model_is_skipped_on_the_next_turn(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, {CHAIN[0]})
    turn(core, clock)
    fake.calls.clear()
    clock.t += 120  # two minutes later: past the old 15 s cooldown, inside the new one
    resp, took = turn(core, clock)
    assert resp.status == "ok"
    assert CHAIN[0] not in [m for _, m, _ in fake.calls]
    assert took < 5, took


def test_the_timeout_cooldown_comes_from_config(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, {CHAIN[0]}, timeout_cooldown_seconds=30)
    turn(core, clock)
    clock.t += 31
    fake.calls.clear()
    turn(core, clock)
    assert fake.calls[0][1] == CHAIN[0]  # cooled down for 30 s only, so it is tried again


def test_the_answer_chain_has_a_total_deadline(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, set(CHAIN), chat_deadline_seconds=90)
    resp, took = turn(core, clock)
    assert resp.status == "error"
    assert took <= 90 + 0.001, took
    answer_calls = [c for c in fake.calls if c[0] == "answer"]
    assert [m for _, m, _ in answer_calls] == CHAIN[:2]
    assert answer_calls[1][2] == 30.0  # the second call gets only what is left
    assert not [c for c in fake.calls if c[0] == "librarian"]


def test_a_call_cut_short_by_the_deadline_does_not_cool_the_model(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, set(CHAIN), chat_deadline_seconds=90)
    turn(core, clock)
    assert core.router.health.cooling("qwen", CHAIN[0]) is not None  # used its full timeout
    assert core.router.health.cooling("qwen", CHAIN[1]) is None  # only had 30 s of the deadline


def test_quota_exhausted_still_skips_fast(tmp_path: Path) -> None:
    from sai.models.route_health import _BLOCKING

    assert _BLOCKING["QUOTA_EXHAUSTED"] == 30 * 60


def test_librarian_start_and_end_events_carry_no_text(tmp_path: Path) -> None:
    core, fake, clock = make(tmp_path, set())
    resp = core.handle(SaiRequest(input="how do I scale Kubernetes"))
    events = [e.to_safe_dict() for e in core.events.get_events_for_run(resp.run_id)]
    kinds = [e["event_type"] for e in events]
    assert RuntimeEventType.LIBRARIAN_STARTED.value in kinds and RuntimeEventType.LIBRARIAN_COMPLETED.value in kinds
    assert kinds.index(RuntimeEventType.LIBRARIAN_STARTED.value) < kinds.index(RuntimeEventType.CORE_RESPONSE_STARTED.value)
    done = next(e for e in events if e["event_type"] == RuntimeEventType.LIBRARIAN_COMPLETED.value)
    assert set(done["safe_metadata"]) <= {"provider", "model", "latency_ms", "outcome", "reason", "workspace_id"}
    assert done["safe_metadata"]["outcome"] == "ran" and done["safe_metadata"]["model"] == CHAIN[0]
    assert "Kubernetes" not in str(done)
