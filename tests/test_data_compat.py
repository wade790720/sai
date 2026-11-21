"""Today's rows of every "your data" store load with zero skipped rows (data-safety.md).

The fixtures come from scripts/data_compat_fixtures.py. A format change that cannot read
them fails here, before any person's old rows drop out of the screen.
"""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path

import pytest

from sai.runtime import data_compat
from sai.runtime import server as srv
from tests.test_reset_context_workspace import _serve

FIXTURES = Path(__file__).parent / "fixtures" / "data_compat"


def _core_with_fixtures():
    core = srv._build_core(True)
    for files, _count in data_compat.STORES.values():
        for name, path in files(core).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIXTURES / name, path)
    return srv._build_core(True), core


@pytest.mark.parametrize("key", sorted(data_compat.STORES))
def test_each_store_has_a_fixture_with_rows(key: str) -> None:
    files, _count = data_compat.STORES[key]
    for name in files(srv._build_core(True)):
        assert (FIXTURES / name).read_bytes().strip(), f"{name} is empty"


def test_todays_rows_load_with_zero_skips() -> None:
    core, _ = _core_with_fixtures()
    counts = {key: count(core) for key, (_files, count) in data_compat.STORES.items()}
    assert counts == dict.fromkeys(data_compat.STORES, 0)
    assert data_compat.skipped(core) == {}
    assert len(core.conversations._messages) == 40


def test_a_broken_message_line_shows_on_settings(monkeypatch) -> None:
    core, first = _core_with_fixtures()
    with first.conversations._messages_file().open("a", encoding="utf-8") as f:
        f.write("not json\n")
    core = srv._build_core(True)
    assert len(core.conversations._messages) == 40  # the other messages still load
    httpd, base = _serve(monkeypatch, core)
    try:
        with urllib.request.urlopen(f"{base}/v1/settings/data-skips") as resp:
            body = json.loads(resp.read())
    finally:
        httpd.shutdown()
    assert body == {"ok": True, "skipped": {"conversations": 1}}


def test_unreadable_settings_file_counts_as_one() -> None:
    core = srv._build_core(True)
    core.router.settings.path.parent.mkdir(parents=True, exist_ok=True)
    core.router.settings.path.write_text("{not json", encoding="utf-8")
    assert data_compat.skipped(srv._build_core(True)) == {"provider_settings": 1}
