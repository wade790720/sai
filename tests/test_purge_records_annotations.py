"""scripts/purge_records.py also removes message annotations (RUNTIME-ANSWER-THEN-RELATE-001)."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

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


def _run(root: Path, plan: dict) -> subprocess.CompletedProcess[str]:
    plan_file = root / "plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    args = [
        sys.executable,
        "-X",
        "utf8",
        str(SCRIPT),
        "--plan",
        str(plan_file),
        "--root",
        str(root),
        "--confirm",
        "--port",
        str(port),
    ]
    return subprocess.run(args, check=False, capture_output=True, text=True, encoding="utf-8", timeout=60)


def _files(root: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in (root / "data").rglob("*") if p.is_file()}


def test_a_message_stored_with_and_without_a_workspace_stops_the_purge_before_any_write(tmp_path: Path) -> None:
    conv = tmp_path / "data" / "conversations"
    store = ConversationStore(persist=True, persist_dir=conv)
    thread = store.create_thread(workspace_id=WS, title="gone")
    mixed, noted = (
        store.append_message(thread_id=thread.id, role="ASSISTANT", content=c, workspace_id=WS)
        for c in ("mixed", "noted")
    )
    bare = {k: v for k, v in mixed.to_safe_dict().items() if k != "workspace_id"}
    with (conv / "messages.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(bare) + "\n")
    note = {"message_id": noted.id, "workspace_id": WS, "metadata": {"relate": {}}}
    (conv / "message_annotations.jsonl").write_text(json.dumps(note) + "\n", encoding="utf-8")
    before = _files(tmp_path)

    out = _run(tmp_path, {"threads": [thread.id]})

    assert out.returncode != 0
    assert _files(tmp_path) == before
    assert mixed.id in out.stderr and "No store was changed" in out.stderr
    assert noted.id not in out.stderr


@pytest.mark.parametrize(
    ("threads", "row"),
    [([None, "absent"], '{"id": "t"}'), (["t"], "5")],
    ids=["a null id in the plan", "a row that is no record"],
)
def test_what_stops_a_later_store_leaves_the_earlier_one_unchanged(tmp_path: Path, threads: list, row: str) -> None:
    for rel, text in (("outcomes/outcomes.jsonl", '{"id": "a"}'), ("conversations/threads.jsonl", row)):
        path = tmp_path / "data" / rel
        path.parent.mkdir(parents=True)
        path.write_text(text + "\n", encoding="utf-8")
    before = _files(tmp_path)

    out = _run(tmp_path, {"outcomes": ["a"], "threads": threads})

    assert out.returncode != 0
    assert _files(tmp_path) == before


def test_a_plan_cannot_name_annotations_directly(tmp_path: Path, monkeypatch, capsys) -> None:
    purge = _purge_module()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"message_annotations": ["x"]}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["purge_records.py", "--plan", str(plan), "--root", str(tmp_path)])
    assert purge.main() == 2 and "unknown store" in capsys.readouterr().out
