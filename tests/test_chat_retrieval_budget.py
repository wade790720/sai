"""The chat retrieval budget follows the window of the model expected to answer."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models.providers import codex_cli
from sai.models.providers.mock import MockProvider
from sai.runtime.core import SaiCore
from sai.runtime.knowledge_retriever import DEFAULT_CHAR_BUDGET, MAX_CHAR_BUDGET, char_budget_for
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_living_004r1 import build_workspace


@pytest.mark.parametrize("window, budget", [
    (None, DEFAULT_CHAR_BUDGET),       # no capability data: today's 1,500
    (32_000, DEFAULT_CHAR_BUDGET),     # small window: never below 1,500
    (272_000, 5_440),                  # 2 % of the window
    (1_000_000, MAX_CHAR_BUDGET),      # large window: the ceiling
])
def test_budget_by_window(window, budget):
    assert char_budget_for(window) == budget


ROWS = {"models": [
    {"slug": "gpt-big", "visibility": "list", "context_window": 500_000},
    {"slug": "gpt-mid", "visibility": "list", "context_window": 272_000},
    {"slug": "gpt-hidden", "visibility": "hide", "context_window": 100_000},
    {"slug": "gpt-blank", "visibility": "list"},
]}


def _prints(stdout: str, returncode: int = 0):
    """A fake `codex debug models` run: it writes into the file the provider hands it."""
    def run(*a, **k):
        k["stdout"].write(stdout.encode("utf-8"))
        return subprocess.CompletedProcess(a, returncode)
    return run


def _codex(monkeypatch, stdout: str, returncode: int = 0) -> codex_cli.CodexCliProvider:
    p = codex_cli.CodexCliProvider(command="codex-fake")
    monkeypatch.setattr(p, "resolve_command", lambda: "codex-fake")
    monkeypatch.setattr(codex_cli.subprocess, "run", _prints(stdout, returncode))
    return p


def test_codex_window_comes_from_the_cli_model_list(monkeypatch):
    p = _codex(monkeypatch, json.dumps(ROWS))
    assert p.list_models() == ["gpt-big", "gpt-mid", "gpt-blank"]
    assert p.context_window("gpt-big") == 500_000
    assert p.context_window("") == 272_000  # the CLI default: the smallest listed window
    assert p.context_window("gpt-hidden") is None
    assert p.context_window("gpt-blank") is None
    assert p.context_window("gpt-unknown") is None


def test_codex_window_unknown_when_the_cli_fails(monkeypatch):
    assert _codex(monkeypatch, "", returncode=1).context_window("gpt-big") is None


def _counting_codex(monkeypatch, run):
    p = codex_cli.CodexCliProvider(command="codex-fake")
    monkeypatch.setattr(p, "resolve_command", lambda: "codex-fake")
    calls = []

    def fake_run(*a, **k):
        calls.append(k)
        return run(*a, **k)
    monkeypatch.setattr(codex_cli.subprocess, "run", fake_run)
    return p, calls


def test_codex_window_is_cached_and_expires(monkeypatch):
    p, calls = _counting_codex(monkeypatch, _prints(json.dumps(ROWS)))
    now = [1000.0]
    monkeypatch.setattr(codex_cli.time, "monotonic", lambda: now[0])
    assert p.context_window("gpt-big") == 500_000
    assert p.context_window("gpt-mid") == 272_000
    assert len(calls) == 1  # the second turn spawns no subprocess
    assert calls[0]["timeout"] <= 5  # a cold read never holds the turn long
    now[0] += p.ROWS_CACHE_S + 1
    assert p.context_window("gpt-big") == 500_000
    assert len(calls) == 2  # the cache expired


def test_codex_window_failure_and_timeout_give_the_default_budget(monkeypatch):
    def hang(*a, **k):
        raise subprocess.TimeoutExpired(a[0], k["timeout"])
    for run in (hang, _prints("", returncode=1)):
        p, calls = _counting_codex(monkeypatch, run)
        assert p.context_window("") is None
        assert char_budget_for(p.context_window("")) == DEFAULT_CHAR_BUDGET
        assert len(calls) == 1  # a failed read is not retried on the next turn


LONG = " ".join(f"compost layer {i} keeps the heap warm and moist." for i in range(400))


def _core(tmp_path, window):
    root = build_workspace(tmp_path / "ws", scope_id=DEFAULT_WORKSPACE_ID, concepts=[],
                           sources={"source.compost": ("Compost notes", LONG)})
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False,
                   knowledge=WorkspaceKnowledgeStore(persist_dir=root))
    core.assembler.hybrid_retriever.index_root = tmp_path / "vector_index"
    core.router.providers["fake"] = SimpleNamespace(model="m1", context_window=lambda model: window)
    return core


@pytest.mark.parametrize("window, budget", [(32_000, 1_500), (1_000_000, 8_000), (None, 1_500)])
def test_turn_records_budget_and_truncates(tmp_path, window, budget):
    core = _core(tmp_path, window)
    request = SaiRequest(input="what do my compost notes say about the heap", metadata={"provider": "fake"})
    assembled = core.assembler.assemble(request, ConversationSession())
    assert "[truncated]" in assembled.prompt  # the last item cut at the budget still says so
    resp = core.handle(request)
    trace = core.run_summary(resp.run_id)["retrieval"]  # the turn's record
    assert trace == assembled.retrieval
    assert trace["char_budget"] == budget
    assert trace["budget_provider"] == "fake" and trace["budget_model"] == "m1"
    assert trace["context_window"] == window
    assert 0 < trace["chars_used"] <= budget
    assert budget - trace["chars_used"] < 100  # the long segment filled the budget


def test_mock_turn_keeps_the_old_budget(tmp_path):
    core = _core(tmp_path, 1_000_000)
    resp = core.handle(SaiRequest(input="what do my compost notes say about the heap"))
    trace = core.run_summary(resp.run_id)["retrieval"]
    assert trace["budget_provider"] == "mock" and trace["char_budget"] == DEFAULT_CHAR_BUDGET


class _Answering(MockProvider):
    """Answers like mock, under its own name and window."""

    def __init__(self, name, window):
        super().__init__()
        self.name, self.model, self._window = name, f"{name}-m", window

    def context_window(self, model):
        return self._window

    def generate(self, prompt, **kwargs):
        resp = super().generate(prompt, **kwargs)
        resp.provider = self.name
        return resp


def test_budget_route_is_the_route_that_answers(tmp_path):
    """routing_rules.default disagrees with the GENERAL order; the budget still follows the answer."""
    core = SaiCore(prefer_mock=False, development_mode=False, growth_enabled=False)
    core.router.providers["anthropic"] = _Answering("anthropic", 1_000_000)
    core.router.providers["openai"] = _Answering("openai", 32_000)
    core.router.config.setdefault("routing_rules", {})["default"] = ["openai", "anthropic", "mock"]
    resp = core.handle(SaiRequest(input="hello"))
    trace = core.run_summary(resp.run_id)["retrieval"]
    assert resp.provider == trace["budget_provider"] == "anthropic"
    assert trace["char_budget"] == MAX_CHAR_BUDGET
