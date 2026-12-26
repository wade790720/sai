"""SaaS readiness (F.3 #22): the UI build reads fixtures and docs, never data/,
and a checkout without docs/source still gets a (empty) docs bundle."""

from __future__ import annotations

import importlib.util
import json
import sys

from sai.paths import get_sai_root

ROOT = get_sai_root()


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_docs_bundle_is_empty_not_failed_without_docs_source(tmp_path, monkeypatch):
    builder = _load("build_docs_bundle")
    empty = tmp_path / "nowhere"
    out = tmp_path / "docs.bundle.json"
    for name in ("SOURCE", "HANDBOOK"):
        monkeypatch.setattr(builder, name, empty)
    monkeypatch.setattr(builder, "OUT", out)

    assert builder.main() == 0
    bundle = json.loads(out.read_text(encoding="utf-8"))
    assert bundle["_generated"] is True
    assert bundle["spec"] == {} and bundle["state"] == {} and bundle["decisions"] == {}
    assert bundle["log"] == [] and bundle["scenes"] == {}
