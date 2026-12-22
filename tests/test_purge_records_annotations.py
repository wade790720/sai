"""scripts/purge_records.py also removes message annotations (RUNTIME-ANSWER-THEN-RELATE-001)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sai.runtime.conversation import ConversationStore

WS = "workspace.local-default"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "purge_records.py"


def _purge_module():
    spec = importlib.util.spec_from_file_location("purge_records", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_removing_a_thread_removes_its_message_annotations_only(tmp_path: Path) -> None:
    conv = tmp_path / "data" / "conversations"
    store = ConversationStore(persist=True, persist_dir=conv)
    gone, kept = (store.create_thread(workspace_id=WS, title=t) for t in ("gone", "kept"))
    a = store.append_message(thread_id=gone.id, role="ASSISTANT", content="a", workspace_id=WS, run_id="run_a")
    b = store.append_message(thread_id=kept.id, role="ASSISTANT", content="b", workspace_id=WS, run_id="run_b")
    notes = conv / "message_annotations.jsonl"
    with notes.open("a", encoding="utf-8") as f:
        for message, cite in ((a, "S1"), (b, "S2")):
            f.write(json.dumps({"message_id": message.id, "workspace_id": WS,
                                "metadata": {"relate": {"related_ids": [cite]}}}) + "\n")
        f.write(json.dumps({"message_id": a.id, "workspace_id": "workspace.other", "metadata": {"relate": {}}}) + "\n")

    purge = _purge_module()
    assert purge.purge(tmp_path, {"threads": [gone.id]}, apply=False) == 3
    assert len(_rows(notes)) == 3
    assert purge.purge(tmp_path, {"threads": [gone.id]}, apply=True) == 3

    left = _rows(notes)
    assert {(r["message_id"], r["workspace_id"]) for r in left} == {(b.id, WS), (a.id, "workspace.other")}
    assert len(list(conv.glob("message_annotations.jsonl.*.purge-backup"))) == 1
    reloaded = ConversationStore(persist=True, persist_dir=conv)
    assert reloaded.get_thread(gone.id) is None
    assert reloaded.list_messages(kept.id, workspace_id=WS)[0].metadata["relate"]["related_ids"] == ["S2"]
    assert reloaded.stats()["skipped_lines"] == 0


def test_a_second_purge_keeps_the_backup_of_the_first(tmp_path: Path) -> None:
    store = tmp_path / "data" / "outcomes" / "outcomes.jsonl"
    store.parent.mkdir(parents=True)
    store.write_text('{"id": "a"}\n{"id": "b"}\n{"id": "c"}\n', encoding="utf-8")

    purge = _purge_module()
    purge.purge(tmp_path, {"outcomes": ["a"]}, apply=True)
    purge.purge(tmp_path, {"outcomes": ["b"]}, apply=True)

    assert [r["id"] for r in _rows(store)] == ["c"]
    backups = sorted(store.parent.glob("*.purge-backup"))
    assert [[r["id"] for r in _rows(b)] for b in backups] == [["a", "b", "c"], ["b", "c"]]


def test_a_plan_cannot_name_annotations_directly(tmp_path: Path, monkeypatch, capsys) -> None:
    purge = _purge_module()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"message_annotations": ["x"]}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["purge_records.py", "--plan", str(plan), "--root", str(tmp_path)])
    assert purge.main() == 2 and "unknown store" in capsys.readouterr().out
