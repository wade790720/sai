"""Live board backend: the loop heartbeat and /v1/system.

The 3D board answers "which background processes are alive" from two things the
runtime can actually know - a heartbeat file the loop writes, and stats the
stores already keep. No network, no paid calls, temp roots only.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.runtime import heartbeat


@pytest.fixture
def hb_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(heartbeat, "get_data_dir", lambda: tmp_path)
    return tmp_path


def _write(state: str = "running", *, age_s: float = 0.0, interval: float = 2.0) -> None:
    heartbeat.write_loop_heartbeat(
        state=state, ticks=5, interval_s=interval, started_at="2026-09-22T00:00:00+00:00",
        active_universe="general",
    )
    if age_s:
        path = heartbeat.heartbeat_path()
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["last_tick_at"] = (
            datetime.now(timezone.utc) - timedelta(seconds=age_s)
        ).isoformat(timespec="seconds")
        path.write_text(json.dumps(raw), encoding="utf-8")


def test_no_file_is_not_seen_not_stopped(hb_dir):
    # "never ran here" and "ran and stopped" are different facts.
    assert heartbeat.read_loop_status() == {"state": "NOT_SEEN"}


def test_fresh_heartbeat_is_running(hb_dir):
    _write()
    s = heartbeat.read_loop_status()
    assert s["state"] == "RUNNING"
    assert s["ticks"] == 5 and s["active_universe"] == "general"


def test_silent_loop_goes_stale(hb_dir):
    _write(age_s=30)
    assert heartbeat.read_loop_status()["state"] == "STALE"


def test_stale_threshold_follows_the_tick_interval(hb_dir):
    # 3 missed ticks, with a 10s floor: a 60s loop is not stale at 40s.
    _write(age_s=40, interval=60.0)
    assert heartbeat.read_loop_status()["state"] == "RUNNING"
    _write(age_s=200, interval=60.0)
    assert heartbeat.read_loop_status()["state"] == "STALE"


def test_clean_exit_is_stopped_even_when_fresh(hb_dir):
    _write("stopped")
    assert heartbeat.read_loop_status()["state"] == "STOPPED"


@pytest.mark.parametrize("content", ["", "{not json", '{"state": "running"}', "[]"])
def test_corrupt_heartbeat_never_raises(hb_dir, content):
    heartbeat.heartbeat_path().parent.mkdir(parents=True, exist_ok=True)
    heartbeat.heartbeat_path().write_text(content, encoding="utf-8")
    assert heartbeat.read_loop_status()["state"] == "NOT_SEEN"


def test_heartbeat_never_probes_a_pid():
    """On Windows os.kill(pid, 0) TERMINATES the process. Liveness is judged by
    the age of the last tick and by nothing else - checked on the code, not the
    docstring that explains it."""
    import ast

    tree = ast.parse(Path(heartbeat.__file__).read_text(encoding="utf-8"))
    banned_calls = {"kill", "Popen", "terminate", "system", "run"}
    banned_modules = {"psutil", "subprocess", "signal"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in banned_calls:
            raise AssertionError(f"heartbeat touches .{node.attr}")
        if isinstance(node, ast.Import):
            assert not banned_modules & {a.name.split(".")[0] for a in node.names}
        if isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in banned_modules


def test_heartbeat_carries_no_window_or_app_title(hb_dir):
    _write()
    text = heartbeat.heartbeat_path().read_text(encoding="utf-8")
    assert "window" not in text and "app" not in json.loads(text)


def test_write_failure_is_swallowed(hb_dir, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", boom)
    heartbeat.write_loop_heartbeat(
        state="running", ticks=1, interval_s=2.0, started_at="x"
    )  # the loop must not die because it could not say it was alive


# ---------------------------------------------------------------- orchestrator


def _orchestrator(monkeypatch):
    from sai.core import orchestrator as orch_mod

    o = object.__new__(orch_mod.DecisionOrchestrator)
    o.config = {"runtime": {"poll_interval_seconds": 0.0}}
    o._running = False
    o.bus = SimpleNamespace(publish=lambda *a, **k: None)
    o.logger = SimpleNamespace(info=lambda *a, **k: None)
    o.identity = SimpleNamespace(version="t", active_mode="test")
    o.tick = lambda: {"world_state": {"active_universe": "coding"}}
    return o


def test_continuous_loop_beats_and_marks_stopped_on_exit(hb_dir, monkeypatch):
    seen: list[str] = []
    o = _orchestrator(monkeypatch)
    real_tick = o.tick

    def tick():
        seen.append(heartbeat.read_loop_status().get("state"))
        return real_tick()

    o.tick = tick
    o.run(once=False, max_ticks=3)
    assert seen[0] == "RUNNING"  # already beating before the first tick finished
    final = heartbeat.read_loop_status()
    assert final["state"] == "STOPPED" and final["ticks"] == 3
    assert final["active_universe"] == "coding"


def test_one_shot_run_does_not_touch_the_loops_heartbeat(hb_dir, monkeypatch):
    """`sai run` (once) is not the loop. It must not overwrite the real loop's
    file with a stopped marker the moment it finishes."""
    _write()
    _orchestrator(monkeypatch).run(once=True)
    assert heartbeat.read_loop_status()["state"] == "RUNNING"


# ------------------------------------------------------------------ /v1/system


def _core():
    from sai.runtime.core import SaiCore

    return SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False)


def test_system_view_shape_and_no_secrets(hb_dir):
    from sai.runtime.server import _system_view

    _write()
    v = _system_view(_core())
    assert v["runtime"]["state"] == "UP" and v["runtime"]["pid"]
    assert v["loop"]["state"] == "RUNNING"
    ids = [s["id"] for s in v["stores"]]
    assert ids == ["conversations", "memory", "personal", "knowledge", "events", "candidates"]
    assert all(s["state"] in {"OK", "DEGRADED", "OFF"} and isinstance(s["count"], int) for s in v["stores"])
    assert set(v["growth"]) == {"enabled", "last_event_at"}
    blob = json.dumps(v).lower()
    assert "api_key" not in blob and "sk-" not in blob


def test_system_view_labels_belong_to_the_ui(hb_dir):
    from sai.runtime.server import _system_view

    for s in _system_view(_core())["stores"]:
        assert set(s) == {"id", "state", "count"}  # no display strings in the API


def test_system_view_reports_a_missing_loop_honestly(hb_dir):
    from sai.runtime.server import _system_view

    assert _system_view(_core())["loop"] == {"state": "NOT_SEEN"}


def test_growth_off_shows_candidates_store_off(hb_dir):
    from sai.runtime.server import _system_view

    v = _system_view(_core())
    cand = next(s for s in v["stores"] if s["id"] == "candidates")
    assert cand["state"] == "OFF" and v["growth"]["enabled"] is False
