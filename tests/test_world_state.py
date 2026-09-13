"""Tests for WorldState schema."""

from sai.world.world_state import Interruptibility, WorldState


def test_world_state_defaults():
    ws = WorldState()
    assert ws.active_universe == "general"
    assert ws.system.active_app == "unknown"
    assert isinstance(ws.snapshot(), dict)
    assert "timestamp" in ws.snapshot()


def test_world_state_roundtrip():
    ws = WorldState(
        active_universe="coding",
        user={"activity": "coding", "focus": "focused", "interruptibility": "focused"},
    )
    data = ws.snapshot()
    ws2 = WorldState.model_validate(data)
    assert ws2.active_universe == "coding"
    assert ws2.user.interruptibility == Interruptibility.FOCUSED
