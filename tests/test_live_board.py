"""/v1/system: runtime identity and store health from stats the stores already keep.

No network, no paid calls.
"""

from __future__ import annotations

import json


def _core():
    from sai.runtime.core import SaiCore

    return SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False)


def test_system_view_shape_and_no_secrets():
    from sai.runtime.server import _system_view

    v = _system_view(_core())
    assert v["runtime"]["state"] == "UP" and v["runtime"]["pid"]
    assert "loop" not in v
    ids = [s["id"] for s in v["stores"]]
    assert ids == ["conversations", "memory", "personal", "knowledge", "events", "candidates"]
    assert all(s["state"] in {"OK", "DEGRADED", "OFF"} and isinstance(s["count"], int) for s in v["stores"])
    assert set(v["growth"]) == {"enabled", "last_event_at"}
    blob = json.dumps(v).lower()
    assert "api_key" not in blob and "sk-" not in blob


def test_system_view_labels_belong_to_the_ui():
    from sai.runtime.server import _system_view

    for s in _system_view(_core())["stores"]:
        assert set(s) == {"id", "state", "count"}


def test_growth_off_shows_candidates_store_off():
    from sai.runtime.server import _system_view

    v = _system_view(_core())
    cand = next(s for s in v["stores"] if s["id"] == "candidates")
    assert cand["state"] == "OFF" and v["growth"]["enabled"] is False
