"""SaaS readiness (F.3 #22): the UI build reads fixtures and docs, never data/,
and a checkout without docs/source still gets a (empty) docs bundle."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from sai.paths import get_sai_root

ROOT = get_sai_root()


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_knowledge_export_reads_a_ui_fixture_not_data():
    exporter = _load("export_knowledge_ui")
    rel = Path(exporter.SRC).relative_to(ROOT).parts
    assert rel[0] == "ui" and exporter.SRC.is_file(), rel


def test_docs_bundle_is_empty_not_failed_without_docs_source(tmp_path, monkeypatch):
    builder = _load("build_docs_bundle")
    empty = tmp_path / "nowhere"
    out = tmp_path / "docs.bundle.json"
    for name in ("SOURCE", "CONTENT", "HANDBOOK", "DIAGRAMS", "SCENES"):
        monkeypatch.setattr(builder, name, empty)
    monkeypatch.setattr(builder, "OUT", out)

    assert builder.main() == 0
    bundle = json.loads(out.read_text(encoding="utf-8"))
    assert bundle["_generated"] is True
    assert bundle["spec"] == {} and bundle["state"] == {} and bundle["decisions"] == {}
    assert bundle["log"] == [] and bundle["scenes"] == {}
