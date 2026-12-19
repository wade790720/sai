"""Measure the token estimate of 300 imported files. Fake model, no live provider."""

from __future__ import annotations

import json
from pathlib import Path

from tests.knowledge.test_auto_growth import import_files, server, shown

# Re-export the auto-growth server fixture.
__all__ = ["server"]


def test_three_hundred_imported_files_token_estimate(server, tmp_path: Path) -> None:
    _core, base, router = server
    assert _core.auto_growth.grant() is None
    ids = []
    for start in range(0, 300, 50):
        files = {f"f{n:03d}.html": f"檔{n:03d}" for n in range(start, start + 50)}
        ids.extend(import_files(base, files))
    assert len(ids) == 300
    preview = shown(base)["preview"]
    backfill = preview["backfill"]
    assert backfill["sources"] == 300
    report = {
        "method": (
            "Imported 300 HTML files through POST /v1/collections, inventory and release, "
            "the same path as tests/knowledge/test_auto_growth.py. Each page uses "
            "tests.knowledge.test_intake_collection.page. GET /v1/library/auto-growth "
            "preview.backfill is the queue estimator: one token per character plus answer "
            "and prompt allowances, growth and refine. The fake qwen provider is never called."
        ),
        "files": 300,
        "provider": preview["provider"],
        "window_chars": preview["window_chars"],
        "backfill": backfill,
        "default_tokens_then": preview["default_tokens"],
        "qwen_calls": list(router.providers["qwen"].calls),
    }
    (tmp_path / "measure-300.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    assert router.providers["qwen"].calls == []
    assert backfill["tokens"] == 7396200
