"""Tests for deterministic universe routing."""

from sai.core.universe_router import UniverseRouter
from sai.world.world_state import SystemState, WorldState


def _ws(process: str = "", window: str = "", app: str = "") -> WorldState:
    return WorldState(
        system=SystemState(
            active_app=app or process.replace(".exe", ""),
            active_window=window,
            foreground_process=process,
        )
    )


def test_route_lol():
    r = UniverseRouter()
    assert r.route(_ws(process="League of Legends.exe")) == "lol"
    assert r.route(_ws(window="Riot Client")) == "lol"


def test_route_coding():
    r = UniverseRouter()
    assert r.route(_ws(process="Cursor.exe")) == "coding"
    assert r.route(_ws(process="Code.exe", window="Visual Studio Code")) == "coding"
    assert r.route(_ws(window="Windows PowerShell")) == "coding"


def test_route_marketing():
    r = UniverseRouter()
    assert r.route(_ws(window="Meta Ads Manager")) == "marketing"


def test_route_default_general():
    r = UniverseRouter()
    assert r.route(_ws(process="notepad.exe", window="Untitled - Notepad")) == "general"
