"""devlog.py appends to the executions mirror only when a full one already exists."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import devlog  # noqa: E402

ENTRY = {"timestamp": "2026-11-16T00:00:00+08:00", "task_id": "T"}


def test_missing_mirror_is_not_created(tmp_path):
    devlog.append_entry(ENTRY, root=tmp_path)
    assert (tmp_path / "docs/source/LOG.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert not (tmp_path / "data/dev/executions.jsonl").exists()


def test_existing_mirror_gets_the_row(tmp_path):
    mirror = tmp_path / "data/dev/executions.jsonl"
    mirror.parent.mkdir(parents=True)
    mirror.write_text('{"old": 1}\n', encoding="utf-8")
    devlog.append_entry(ENTRY, root=tmp_path)
    lines = mirror.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and '"task_id": "T"' in lines[1]
