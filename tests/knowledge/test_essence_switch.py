"""A saved essence says which model wrote it when an earlier model of the route did not answer."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import essence, essence_batches
from tests.knowledge.test_library_essence_provider_bind_001 import Fake, _router

LONG = "血壓與胰島素要一起控制。" * 500
SOURCES = [{"id": f"s{i}", "title": f"t{i}", "text": LONG} for i in range(1, 5)]
LARGE = 400_000


def _routed(windows: dict[str, int] | None = None, **scripts: str) -> ModelRouter:
    router = _router(qwen_script=scripts)
    for name, size in (windows or {}).items():
        router.providers[name].context_window = lambda _model, size=size: size
    return router


def _row(to: str, reason: str, *, fewer: bool = False) -> dict:
    return {
        "provider": "qwen",
        "from": "qwen-a",
        "to": to,
        "reason": reason,
        **({"fewer_sources": True} if fewer else {}),
    }


def _core(router: ModelRouter, tmp_path) -> SimpleNamespace:
    texts = {s["id"]: s["text"] for s in SOURCES}
    library = SimpleNamespace(
        file=tmp_path / "shelves.jsonl",
        page=lambda sid: {"title": sid, "content_hash": "h"} if sid in texts else None,
        segments=lambda sid: [{"heading": None, "text": texts[sid]}],
        locate=lambda _sid, _quote: {},
    )
    return SimpleNamespace(library=library, router=router, workspace_id="w")


def test_the_first_model_leaves_no_row():
    assert essence.synthesize(_routed(), SOURCES)["model_switches"] == []


def test_a_cooling_first_model_with_a_larger_window_is_named_with_the_cut():
    router = _routed({"qwen": LARGE})
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    result = essence.synthesize(router, SOURCES)
    assert router.providers["qwen"].calls == []
    assert result["model_switches"] == [_row("other-1", "QUOTA_EXHAUSTED", fewer=True)]


@pytest.mark.parametrize("windows", [{}, {"qwen": LARGE, "local_openai_compatible": LARGE}])
def test_a_model_of_the_same_size_is_named_without_a_cut(windows):
    router = _routed(windows)
    router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    assert essence.synthesize(router, SOURCES)["model_switches"] == [_row("other-1", "RATE_LIMITED")]


def test_short_sources_read_whole_are_no_cut():
    router = _routed({"qwen": LARGE})
    router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    result = essence.synthesize(router, [{"id": "s1", "title": "t", "text": "血壓要控制。"}])
    assert result["model_switches"] == [_row("other-1", "RATE_LIMITED")]


def test_a_refusal_in_the_middle_of_the_call_is_named():
    result = essence.synthesize(_routed(**{"qwen-a": "BILLING_REQUIRED"}), SOURCES)
    assert result["model_switches"] == [_row("other-1", "BILLING_REQUIRED")]


def test_the_next_model_of_the_same_service_is_named_as_the_route_names_it():
    router = _router(qwen_script={"qwen-a": "QUOTA_EXHAUSTED"}, qwen_chain=["qwen-a", "qwen-b"])
    answer = router.providers["qwen"].generate_request

    def dated(req: ModelRequest, **kwargs) -> ModelResponse:
        response = answer(req, **kwargs)
        response.model += "-2026-12-01"
        return response

    router.providers["qwen"].generate_request = dated
    assert essence.synthesize(router, SOURCES)["model_switches"] == [_row("qwen-b", "QUOTA_EXHAUSTED")]


def test_a_provider_that_is_off_is_not_named():
    router = _routed()
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    router.settings.update("qwen", enabled=False)
    assert essence.synthesize(router, SOURCES)["model_switches"] == []


def test_a_model_that_answers_again_after_its_cooldown_is_not_named(monkeypatch):
    router = _routed()
    clock = [1000.0]
    monkeypatch.setattr(router.health, "_clock", lambda: clock[0])
    router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    clock[0] += 3600
    assert essence.synthesize(router, SOURCES)["model_switches"] == []
    assert router.providers["qwen"].calls == ["qwen-a"]


def test_a_key_refused_on_another_model_of_the_service_is_named():
    router = _routed()
    router.health.record_success("qwen", "qwen-a", 1.0)
    # Newer than the answer above, so the refused key covers every model of the service.
    now = router.health._clock
    router.health._clock = lambda: now() + 5
    router.health.record_failure("qwen", "qwen-vl", code="AUTH_FAILED", http_status=401)
    result = essence.synthesize(router, SOURCES)
    assert router.providers["qwen"].calls == []
    assert result["model_switches"] == [_row("other-1", "AUTH_FAILED")]


def _recovers_while_the_next_model_writes(router: ModelRouter, monkeypatch) -> None:
    """The next model takes 40 s; the cooldown of qwen-a ends meanwhile and a chat turn is answered by it."""
    clock = [1000.0]
    monkeypatch.setattr(router.health, "_clock", lambda: clock[0])
    other = router.providers["local_openai_compatible"]
    answer = other.generate_request

    def slow(req: ModelRequest, **kwargs) -> ModelResponse:
        clock[0] += 40
        router.providers["qwen"].script = {}
        assert router.generate_request(ModelRequest(prompt="chat")).provider == "qwen"
        return answer(req, **kwargs)

    other.generate_request = slow


@pytest.mark.parametrize("cooling_before_the_call", [True, False])
def test_the_reason_stays_when_the_first_model_recovers_during_the_call(monkeypatch, cooling_before_the_call):
    router = _routed(**({} if cooling_before_the_call else {"qwen-a": "RATE_LIMITED"}))
    _recovers_while_the_next_model_writes(router, monkeypatch)
    if cooling_before_the_call:
        router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    assert essence.synthesize(router, SOURCES)["model_switches"] == [_row("other-1", "RATE_LIMITED")]


def test_a_later_batch_keeps_the_reason_the_run_moved_to_another_service(monkeypatch):
    router = _routed({"qwen": LARGE}, **{"qwen-a": "RATE_LIMITED"})
    _recovers_while_the_next_model_writes(router, monkeypatch)
    other = router.providers["local_openai_compatible"]
    reply = json.loads(other.reply)
    reply["logic"][0]["source_ids"] = ["s1", "s9"]
    other.reply = json.dumps(reply, ensure_ascii=False)
    many = [{"id": f"s{i}", "title": f"t{i}", "text": LONG} for i in range(1, 17)]
    result = essence_batches.read_in_batches(router, many)
    # The first batch was packed for qwen; the second one had the smaller window and qwen no longer refused.
    assert result["model_switches"] == [_row("other-1", "RATE_LIMITED", fewer=True)]


def test_an_old_failure_is_not_the_reason_a_later_model_that_answered_last_goes_first(monkeypatch):
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    clock = [1000.0]
    monkeypatch.setattr(router.health, "_clock", lambda: clock[0])
    router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    router.health.record_success("qwen", "qwen-b", 1.0)
    clock[0] += 30 * 86400
    result = essence.synthesize(router, SOURCES)
    assert router.providers["qwen"].calls == ["qwen-b"]
    assert result["model_switches"] == [_row("qwen-b", "ANSWERED_LAST")]


def test_a_model_never_tried_is_named_when_a_later_one_answered_last():
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    router.health.record_success("qwen", "qwen-b", 1.0)
    assert essence.synthesize(router, SOURCES)["model_switches"] == [_row("qwen-b", "ANSWERED_LAST")]


def test_the_first_model_leaves_no_row_when_a_later_one_answered_too():
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    router.health.record_success("qwen", "qwen-a", 1.0)
    router.health.record_success("qwen", "qwen-b", 1.0)
    assert essence.synthesize(router, SOURCES)["model_switches"] == []


def test_a_reason_met_earlier_in_the_run_outlasts_answered_last(monkeypatch):
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    clock = [1000.0]
    monkeypatch.setattr(router.health, "_clock", lambda: clock[0])
    router.health.record_success("qwen", "qwen-b", 1.0)
    router.health.record_failure("qwen", "qwen-a", code="RATE_LIMITED")
    refusals: dict = {}
    essence.synthesize(router, SOURCES, refusals=refusals)
    clock[0] += 3600
    later = essence.synthesize(router, SOURCES, refusals=refusals)
    assert router.providers["qwen"].calls == ["qwen-b", "qwen-b"]
    assert later["model_switches"] == [_row("qwen-b", "RATE_LIMITED")]


def test_a_model_that_failed_is_named_before_one_that_was_only_not_tried_first():
    router = _router(qwen_chain=["qwen-a", "qwen-b", "qwen-c"], qwen_script={"qwen-b": "QUOTA_EXHAUSTED"})
    router.health.record_success("qwen", "qwen-b", 1.0)
    router.health.record_success("qwen", "qwen-c", 1.0)
    result = essence.synthesize(router, SOURCES)
    assert router.providers["qwen"].calls == ["qwen-b", "qwen-c"]
    assert result["model_switches"] == [{**_row("qwen-c", "QUOTA_EXHAUSTED"), "from": "qwen-b"}]


def test_answered_last_does_not_explain_a_call_bound_to_another_service():
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    router.health.record_success("qwen", "qwen-b", 1.0)
    result = essence.synthesize(router, SOURCES, provider="local_openai_compatible", models=["other-1"])
    assert result["model_switches"] == []


def test_a_service_kept_back_by_an_unreadable_answer_is_named():
    router = _routed()
    router.health.record_failure("qwen", "qwen-a", code="MALFORMED")
    result = essence.synthesize(router, SOURCES)
    assert router.providers["qwen"].calls == []
    assert result["model_switches"] == [_row("other-1", "MALFORMED")]


def test_the_subscription_is_named_when_its_default_model_fails_under_another_name():
    """A failed subscription call reports codex-default; the route holds that model as an empty name."""
    router = _routed()
    qwen = router.providers.pop("qwen")
    qwen.name, qwen.model, qwen.script = "codex_subscription", "", {"": "NOT_CONFIGURED"}
    router.providers["codex_subscription"] = qwen
    router.config["routing_rules"]["default"] = ["codex_subscription", "local_openai_compatible"]
    router.config["privacy_preference"]["balanced"]["allow"].append("codex_subscription")
    router.settings.update("codex_subscription", enabled=True)
    answer = qwen.generate_request

    def shown(req: ModelRequest, **kwargs) -> ModelResponse:
        response = answer(req, **kwargs)
        response.model = "codex-default"
        return response

    qwen.generate_request = shown
    result = essence.synthesize(router, SOURCES)
    assert qwen.calls == [""]
    assert result["model_switches"] == [
        {"provider": "codex_subscription", "from": "", "to": "other-1", "reason": "NOT_CONFIGURED"}
    ]


def test_of_two_passed_over_models_the_one_with_the_most_room_is_named():
    router = _routed({"qwen": LARGE})
    # Settings puts openai before qwen; its window is too small to carry more of each source.
    router.providers["openai"] = Fake("openai", "small-1")
    router.providers["openai"].context_window = lambda _model: 40_000
    router.config["routing_rules"]["default"] = ["openai", "qwen", "local_openai_compatible"]
    router.health.record_failure("openai", "small-1", code="RATE_LIMITED")
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    assert essence.synthesize(router, SOURCES)["model_switches"] == [_row("other-1", "QUOTA_EXHAUSTED", fewer=True)]


def test_batches_give_one_row_for_the_model_that_wrote_them():
    router = _routed({"qwen": LARGE}, **{"qwen-a": "QUOTA_EXHAUSTED"})
    # The first batch was packed for qwen before it refused, so only the later batch reads less.
    many = [{"id": f"s{i}", "title": f"t{i}", "text": LONG} for i in range(1, 17)]
    reply = json.loads(router.providers["local_openai_compatible"].reply)
    reply["logic"][0]["source_ids"] = ["s1", "s9"]
    router.providers["local_openai_compatible"].reply = json.dumps(reply, ensure_ascii=False)
    result = essence_batches.read_in_batches(router, many)
    assert len(result["used"]) == 16
    assert result["model_switches"] == [_row("other-1", "QUOTA_EXHAUSTED", fewer=True)]


def test_a_model_that_only_wrote_the_joined_summary_is_named():
    router = _router(qwen_chain=["qwen-a", "qwen-b"])
    qwen = router.providers["qwen"]
    reply = json.loads(qwen.reply)
    reply["logic"][0]["source_ids"] = ["s1", "s9"]
    qwen.reply = json.dumps(reply, ensure_ascii=False)
    answer = qwen.generate_request

    def out_of_quota_at_the_join(req: ModelRequest, **kwargs) -> ModelResponse:
        if req.system == essence_batches.MERGE_SYSTEM + essence.language_rule(None):
            qwen.script = {"qwen-a": "QUOTA_EXHAUSTED"}
        return answer(req, **kwargs)

    qwen.generate_request = out_of_quota_at_the_join
    many = [{"id": f"s{i}", "title": f"t{i}", "text": LONG} for i in range(1, 17)]
    result = essence_batches.read_in_batches(router, many)
    assert qwen.calls == ["qwen-a", "qwen-a", "qwen-a", "qwen-b"]
    assert result["model_switches"] == [_row("qwen-b", "QUOTA_EXHAUSTED")]


def test_the_row_is_saved_with_the_essence_and_an_older_row_claims_nothing(tmp_path):
    router = _routed({"qwen": LARGE})
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    core = _core(router, tmp_path)
    body = {"source_ids": [s["id"] for s in SOURCES]}
    made = essence.respond(core, body)
    router.health.record_success("qwen", "qwen-a", 1.0)
    found = essence.saved(core, body)
    assert found["model_switches"] == made["model_switches"] == [_row("other-1", "QUOTA_EXHAUSTED", fewer=True)]

    path = tmp_path / "essence.jsonl"
    row = json.loads(path.read_text(encoding="utf-8"))
    del row["result"]["model_switches"]
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    old = essence.saved(core, body)
    assert old["logic"] == made["logic"] and old["stale"] is False and "model_switches" not in old
