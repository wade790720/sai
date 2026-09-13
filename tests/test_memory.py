"""Tests for memory persistence."""

from sai.memory import EpisodicMemory


def test_episodic_write_and_read(tmp_path):
    db = tmp_path / "test.db"
    mem = EpisodicMemory(db_path=db)
    eid = mem.write_episode(
        universe="coding",
        world_state={"active_universe": "coding"},
        decision={"message": "hi"},
        action="",
        outcome="",
    )
    recent = mem.list_recent(5)
    assert any(r["id"] == eid for r in recent)
    assert mem.update_outcome(eid, "positive", "worked")
    updated = mem.list_recent(5)
    row = next(r for r in updated if r["id"] == eid)
    assert row["outcome"] == "positive"
