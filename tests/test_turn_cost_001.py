"""Per-call model log and turn cost report (TURN-COST-001). Mock and fake providers only."""

from __future__ import annotations

import contextvars
import importlib.util
import json
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from sai.models.base import ModelProvider
from sai.models.call_log import CallLog, bind_call_scope, call_scope, current_scope, stage_for, summarize
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

REPO = Path(__file__).resolve().parent.parent


class Fake(ModelProvider):
    def __init__(self, name: str, model: str, script: Optional[dict[str, str]] = None) -> None:
        self.name, self.model, self.script = name, model, script or {}

    def configured(self) -> bool:
        return True

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)

    def generate_request(self, req: ModelRequest, model: Optional[str] = None, **_: Any) -> ModelResponse:
        m = model or self.model
        code = self.script.get(m)
        if code is None:
            return ModelResponse(text="ok", provider=self.name, model=m, status="ok", latency_ms=12.0,
                                 usage={"prompt_tokens": 100, "completion_tokens": 20,
                                        "prompt_tokens_details": {"cached_tokens": 40}})
        return ModelResponse(text="", provider=self.name, model=m, status="error", error=f"{code}",
                             error_code=code, latency_ms=3.0)


def _router(calls: CallLog, script: Optional[dict[str, str]] = None) -> ModelRouter:
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": {"GENERAL": ["qwen-a", "qwen-b"]}}},
        "routing_rules": {"default": ["qwen", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen"]}},
    }
    r = ModelRouter(config=cfg, calls=calls)
    r.providers = {"mock": r.providers["mock"], "qwen": Fake("qwen", "qwen-a", script)}
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r


def test_stage_comes_from_task_type_then_scope_then_capability():
    assert stage_for("default", "GENERAL") == "general"
    with call_scope(run_id="r1", stage="answer"):
        assert stage_for("default", "GENERAL") == "answer"
        assert stage_for("knowledge_extraction", "GENERAL") == "knowledge_extraction"
        with call_scope(stage="librarian"):
            assert current_scope().run_id == "r1" and stage_for(None, "FAST") == "librarian"
        assert current_scope().stage == "answer"
    assert current_scope().run_id is None


def test_each_attempt_is_logged_with_its_run_stage_outcome_and_tokens():
    calls = CallLog()
    r = _router(calls, {"qwen-a": "QUOTA_EXHAUSTED"})
    with call_scope(run_id="run_1", stage="answer"):
        resp = r.generate_request(ModelRequest(prompt="secret prompt text", capability="GENERAL"))
    assert resp.status == "ok" and resp.model == "qwen-b"
    rows = calls.for_run("run_1")
    assert [(x["model"], x["ok"], x["error_code"]) for x in rows] == [("qwen-a", False, "QUOTA_EXHAUSTED"), ("qwen-b", True, None)]
    assert all(x["stage"] == "answer" and x["schema"] == "model_call/1" for x in rows)
    ok = rows[1]
    assert (ok["input_tokens"], ok["output_tokens"], ok["cached_tokens"], ok["latency_ms"]) == (100, 20, 40, 12.0)
    s = summarize(rows)
    assert (s["calls"], s["ok"], s["failed"], s["tokens"]) == (2, 1, 1, 120)
    assert s["by_stage"]["answer"]["calls"] == 2


def test_the_log_persists_reloads_and_never_holds_prompt_text(tmp_path):
    path = tmp_path / "usage" / "calls.jsonl"
    r = _router(CallLog(path))
    with call_scope(run_id="run_2"):
        r.generate_request(ModelRequest(prompt="my private question about salary", capability="GENERAL"))
    text = path.read_text(encoding="utf-8")
    assert "salary" not in text and "private question" not in text
    again = CallLog(path)
    assert [x["run_id"] for x in again.rows()] == ["run_2"]


def test_a_logging_failure_never_breaks_the_call():
    class Broken(CallLog):
        def record(self, **kw: Any) -> dict:
            raise OSError("disk full")

    r = _router(Broken())
    assert r.generate_request(ModelRequest(prompt="hi", capability="GENERAL")).status == "ok"


def test_a_copied_context_carries_the_run_into_a_worker_thread():
    seen: dict[str, Any] = {}

    def turn() -> None:
        bind_call_scope(run_id="run_3", stage="answer")
        ctx = contextvars.copy_context()  # what research.model() does before its deadline thread

        def work() -> None:
            with call_scope(stage="research_plan"):
                seen["scope"] = current_scope()

        t = threading.Thread(target=lambda: ctx.run(work))
        t.start()
        t.join()

    contextvars.copy_context().run(turn)
    assert seen["scope"].run_id == "run_3" and seen["scope"].stage == "research_plan"
    assert current_scope().run_id is None, "the turn's scope does not leak out"


def test_a_core_turn_reports_its_model_calls_in_run_summary(tmp_path):
    from sai.runtime.schema import SaiRequest
    from tests.isolation import isolated_core

    core = isolated_core(tmp_path)
    response = core.handle(SaiRequest(input="what is on my plate today?"))
    summary = core.run_summary(response.run_id)
    calls = summary["model_calls"]
    assert calls["calls"] >= 1 and calls["by_stage"].get("answer", {}).get("calls", 0) >= 1
    assert all(r["run_id"] == response.run_id for r in core.router.calls.for_run(response.run_id))
    assert current_scope().run_id is None


def _load_script():
    spec = importlib.util.spec_from_file_location("turn_cost", REPO / "scripts" / "turn_cost.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["turn_cost"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_report_averages_turns_and_shows_cached_share(tmp_path):
    tc = _load_script()

    def row(run, stage, prov, ok=True, inp=100, out=20, cached=0, ms=500.0, mock=False, code=None):
        return {"schema": "model_call/1", "run_id": run, "stage": stage, "provider": prov, "ok": ok, "mock": mock,
                "error_code": code, "input_tokens": inp, "output_tokens": out, "cached_tokens": cached, "latency_ms": ms}

    rows = [
        row("a", "answer", "qwen", inp=1000, cached=600), row("a", "knowledge_extraction", "qwen"),
        row("b", "answer", "anthropic", inp=1000), row("b", "answer", "qwen", ok=False, inp=0, out=0, code="RATE_LIMITED"),
        row("b", "answer", "mock", mock=True),
    ]
    path = tmp_path / "calls.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    lines: list[str] = []
    result = tc.report(tc.load(path), out=lines.append)
    assert result["runs"] == 2 and result["total"]["calls"] == 4, "mock left out"
    assert result["per_run"]["calls"] == 2 and result["per_run"]["tokens"] == (1020 + 120 + 1020) / 2
    assert round(result["caching"]["qwen"]["cached_pct"]) == round(600 / 1100 * 100)
    assert result["caching"]["anthropic"]["cached_pct"] == 0
    assert result["errors"] == {"qwen:RATE_LIMITED": 1}
    assert any(line.startswith("answer") for line in lines)
