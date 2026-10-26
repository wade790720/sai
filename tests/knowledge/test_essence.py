"""ESSENCE-SYNTHESIS-001: one reading, cited stances, no files."""

import json
import os
import subprocess
import sys
from pathlib import Path

from sai.models.schema import ModelResponse
from sai.runtime.essence import MAX_SOURCES, catalogue, parse, respond, synthesize


class _Seg:
    def __init__(self, text: str) -> None:
        self.text = text


class _Knowledge:
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts

    def get_segments(self, source_id: str, *, scope_id: str):
        text = self.texts.get(source_id)
        return [] if text is None else [_Seg(text)]


class _Library:
    def __init__(self, pages: dict[str, dict]) -> None:
        self.pages = pages

    def page(self, source_id: str):
        return self.pages.get(source_id)

    def list_sources(self, *, topic: str = "", domain: str = "", q: str = ""):
        return [page for page in self.pages.values() if page.get("topic") == topic]


class _Router:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = []

    def generate_request(self, request, **kwargs):
        self.calls.append(request)
        return ModelResponse(text=self.text, provider="mock", model="mock", status="ok")


def test_a_stance_without_a_catalogue_id_is_dropped_and_the_logic_stays():
    payload = {
        "logic": "Both sources treat the list price as the number a buyer sees first.",
        "stances": [
            {"source_id": "source.a", "position": "The list price is published."},
            {"source_id": "source.missing", "position": "This source was not in the catalogue."},
            {"position": "No id at all."},
        ],
    }
    router = _Router(json.dumps(payload))
    result = synthesize(router, [
        {"id": "source.a", "title": "A", "text": "The list price is published."},
        {"id": "source.b", "title": "B", "text": "Buyers see the list price first."},
    ], question="What do they share?")
    assert result["ok"] is True
    assert result["logic"]
    assert result["stances"] == [{"source_id": "source.a", "position": "The list price is published."}]
    assert result["dropped"] == 2
    assert len(router.calls) == 1


def test_the_catalogue_stops_at_eight_sources():
    sources = [{"id": f"source.{i}", "title": str(i), "text": "x" * 2000} for i in range(10)]
    rows = catalogue(sources)
    assert len(rows) == MAX_SOURCES
    assert len(rows[0]["text"]) == 1200
    assert rows[-1]["id"] == "source.7"


def test_a_source_outside_this_workspace_is_not_read():
    pages = {
        "source.here": {"id": "source.here", "title": "Here", "topic": "定價"},
    }
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge({"source.here": "The list price is what a buyer sees."})
    core.library = _Library(pages)
    core.router = _Router(json.dumps({
        "logic": "The list price is the published number.",
        "stances": [{"source_id": "source.here", "position": "It is published."}],
    }))
    result = respond(core, {"source_ids": ["source.here", "source.elsewhere"]})
    assert result["used"] == ["source.here"]
    assert "source.elsewhere" not in core.router.calls[0].prompt


def test_a_topic_reads_only_sources_on_that_shelf():
    pages = {
        "source.here": {"id": "source.here", "title": "Here", "topic": "定價"},
        "source.other": {"id": "source.other", "title": "Other", "topic": "成本"},
    }
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge({
        "source.here": "The list price is published.",
        "source.other": "Cost is not the price.",
    })
    core.library = _Library(pages)
    core.router = _Router(json.dumps({
        "logic": "The list price is the published number.",
        "stances": [{"source_id": "source.here", "position": "It is published."}],
    }))
    result = respond(core, {"topic": "定價"})
    assert result["used"] == ["source.here"]
    assert "source.other" not in core.router.calls[0].prompt


def test_an_empty_logic_is_not_a_result():
    assert parse('{"logic": "  ", "stances": []}', {"source.a"}) is None


def test_eval_script_finishes_ten_fixtures():
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "eval_essence.py")],
        cwd=root, capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.count("\nlogic:") == 10
