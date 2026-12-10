"""The five eval scripts default to the ChatGPT subscription and still take qwen by flag. No model call."""

from __future__ import annotations

import subprocess
import sys

import pytest

from scripts import eval_cross_region_links, eval_long_documents, eval_support, library_benchmark, refine_eval


class Stop(Exception):
    pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    """main() and spawn() write os.environ; monkeypatch puts these back afterwards."""
    for name in ("SAI_CODEX_SUBSCRIPTION", "SAI_ROOT", "DASHSCOPE_API_KEY"):
        monkeypatch.setenv(name, "")
    return tmp_path


def _child_env(monkeypatch) -> list[dict]:
    seen: list[dict] = []

    def call(*_a, env=None, **_k) -> int:
        seen.append(env)
        return 0

    monkeypatch.setattr(subprocess, "call", call)
    return seen


def test_cross_region_links_runs_on_the_plan_unless_qwen_is_named(monkeypatch, env):
    import os

    got = []
    monkeypatch.setattr(eval_cross_region_links, "PROVIDER", eval_cross_region_links.PROVIDER)
    monkeypatch.setattr(eval_cross_region_links, "run", lambda approach, model, *_a: got.append(model))
    monkeypatch.setattr(eval_cross_region_links, "scratch_root", lambda: env)
    assert eval_cross_region_links.main(["run", "--approach", "baseline", "--out", str(env)]) == 0
    assert (eval_cross_region_links.PROVIDER, got) == ("codex_subscription", [""])
    assert os.environ["SAI_CODEX_SUBSCRIPTION"] == "1"
    with pytest.raises(SystemExit, match="--env-file"):
        eval_cross_region_links.main(["run", "--approach", "baseline", "--provider", "qwen", "--out", str(env)])
    dotenv = env / "keys.env"
    dotenv.write_text("DASHSCOPE_API_KEY=k\n", encoding="utf-8")
    eval_cross_region_links.main(
        ["run", "--approach", "baseline", "--provider", "qwen", "--env-file", str(dotenv), "--out", str(env)]
    )
    assert (eval_cross_region_links.PROVIDER, got[-1]) == ("qwen", "qwen3.8-max")


def test_refine_eval_runs_on_the_plan_unless_qwen_is_named(monkeypatch, env):
    got: list[dict] = []

    def run(out, **kw):
        got.append(kw)
        return {"fixtures": {}}

    monkeypatch.setattr(refine_eval, "run", run)
    refine_eval.main(["--out", str(env)])
    refine_eval.main(["--out", str(env), "--provider", "qwen"])
    assert [(k["provider"], k["model"]) for k in got] == [("codex_subscription", ""), ("qwen", "qwen3.8-flash")]
    seen = _child_env(monkeypatch)
    refine_eval.main(["--spawn", "--out", str(env)])
    assert seen[0]["SAI_CODEX_SUBSCRIPTION"] == "1"


def test_eval_support_spawns_on_the_plan_without_a_key_file(monkeypatch, env):
    seen = _child_env(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["eval_support.py", "--live", "--spawn"])
    assert eval_support.main() == 0
    assert seen[0]["SAI_CODEX_SUBSCRIPTION"] == "1"
    monkeypatch.setattr(sys, "argv", ["eval_support.py", "--live", "--spawn", "--provider", "qwen"])
    with pytest.raises(SystemExit):
        eval_support.main()


def test_long_documents_default_to_the_plan_then_groq(monkeypatch, env):
    got = []

    def run(models, *_a):
        got.append(models)
        return {"runs": []}

    monkeypatch.setattr(eval_long_documents, "run", run)
    eval_long_documents.main([])
    assert got == [[("codex_subscription", ""), ("groq", "openai/gpt-oss-120b")]]
    seen = _child_env(monkeypatch)
    eval_long_documents.main(["--spawn"])
    eval_long_documents.main(["--spawn", "--models", "qwen:qwen-plus"])
    assert [e.get("SAI_CODEX_SUBSCRIPTION") for e in seen] == ["1", ""]


def test_library_benchmark_answers_on_the_plan_then_groq(monkeypatch, env):
    got = []

    def spawn(root, env_file, log, codex=False):
        got.append(codex)
        raise Stop

    monkeypatch.setattr(library_benchmark, "spawn", spawn)
    with pytest.raises(Stop):
        library_benchmark.main(["--spawn"])
    with pytest.raises(Stop):
        library_benchmark.main(["--spawn", "--answer-providers", "groq,qwen"])
    assert got == [True, False]
