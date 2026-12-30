"""scripts/purge_records.py also removes message annotations (RUNTIME-ANSWER-THEN-RELATE-001)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from sai.runtime.conversation import ConversationStore
from tests.ports import free_port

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
        str(free_port()),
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


PLAN = {"outcomes": ["a"], "threads": ["gone"]}
STORES = {
    "outcomes/outcomes.jsonl": [{"id": "a"}, {"id": "b"}],
    "conversations/threads.jsonl": [{"id": "gone"}, {"id": "kept"}],
    "conversations/messages.jsonl": [
        {"id": "m1", "thread_id": "gone", "workspace_id": WS},
        {"id": "m2", "thread_id": "kept", "workspace_id": WS},
    ],
    "conversations/message_annotations.jsonl": [
        {"message_id": "m1", "workspace_id": WS},
        {"message_id": "m2", "workspace_id": WS},
    ],
}


def _made(root: Path) -> Path:
    for rel, rows in STORES.items():
        path = root / "data" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return root


def _contents(root: Path, pattern: str = "*.jsonl") -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (root / "data").rglob(pattern)}


@pytest.fixture
def one_good_run(tmp_path: Path) -> dict[str, bytes]:
    root = _made(tmp_path / "good")
    assert _purge_module().purge(root, PLAN, apply=True) == 4
    return _contents(root)


def _refuse_renames(patch: pytest.MonkeyPatch, refused) -> None:
    """`refused(renames done so far, name of the store)` says which renames another program stops."""
    real = os.replace
    done: list[str] = []

    def replace(src, dst):
        if refused(done, Path(dst).name):
            raise PermissionError(13, "another program has the file open", str(dst))
        real(src, dst)
        done.append(Path(dst).name)

    patch.setattr(os, "replace", replace)
    patch.setattr(Path, "replace", replace)
    patch.setattr("sai.attachments.store.time.sleep", lambda _s: None)


@pytest.mark.parametrize(
    "fault",
    ["the disk is full", "the disk is full at a backup", "the second store is in use", "the last store is in use"],
)
def test_a_purge_that_fails_part_way_changes_no_store_and_the_next_run_ends_like_one_good_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, one_good_run: dict[str, bytes], fault: str
) -> None:
    root = _made(tmp_path / "failed")
    before = _contents(root)
    purge = _purge_module()
    with monkeypatch.context() as patch:
        if fault == "the disk is full":
            real = Path.write_text

            def write_text(self: Path, data: str, *args, **kwargs):
                if self.name == "messages.jsonl.tmp":
                    real(self, data[:5], *args, **kwargs)
                    raise OSError(28, "No space left on device", str(self))
                return real(self, data, *args, **kwargs)

            patch.setattr(Path, "write_text", write_text)
        elif fault == "the disk is full at a backup":
            real_bytes = Path.write_bytes

            def write_bytes(self: Path, data: bytes) -> int:
                if self.name.startswith("messages.jsonl."):
                    real_bytes(self, data[:5])
                    raise OSError(28, "No space left on device", str(self))
                return real_bytes(self, data)

            patch.setattr(Path, "write_bytes", write_bytes)
        else:
            stop_at = 1 if fault.startswith("the second") else 3
            tries: list[int] = []

            def refused(done: list[str], _name: str) -> bool:
                if len(done) == stop_at and len(tries) < 6:
                    tries.append(1)
                    return True
                return False

            _refuse_renames(patch, refused)
        with pytest.raises(SystemExit, match="No store was changed"):
            purge.purge(root, PLAN, apply=True)

    assert _contents(root) == before
    backups = _contents(root, "*.purge-backup")
    assert backups
    assert all(content == before[name.split(".jsonl.")[0] + ".jsonl"] for name, content in backups.items())
    assert not list(root.rglob("*.tmp"))

    assert purge.purge(root, PLAN, apply=True) == 4
    assert _contents(root) == one_good_run
    assert backups.items() <= _contents(root, "*.purge-backup").items(), "no backup is deleted or changed"


@pytest.mark.parametrize("held", ["every store", "the messages, once they are changed"])
def test_a_purge_that_cannot_put_a_store_back_names_it_and_its_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, one_good_run: dict[str, bytes], held: str
) -> None:
    def refused(done: list[str], name: str) -> bool:
        if held == "every store":
            return len(done) >= 2
        return name == "outcomes.jsonl" or (name == "messages.jsonl" and name in done)

    root = _made(tmp_path / "failed")
    before = _contents(root)
    purge = _purge_module()
    with monkeypatch.context() as patch:
        _refuse_renames(patch, refused)
        with pytest.raises(SystemExit) as stop:
            purge.purge(root, PLAN, apply=True)

    after = _contents(root)
    changed = {name for name in before if after[name] != before[name]}
    assert len(changed) == 2
    said = str(stop.value)
    for name in before:
        [backup] = (root / "data").rglob(f"{name}.*.purge-backup")
        assert backup.read_bytes() == before[name]
        assert (str(backup) in said) == (name in changed), said
    unchanged = said.partition("Not changed:")[2]
    assert all((name in unchanged) == (name not in changed) for name in before), said

    purge.purge(root, PLAN, apply=True)
    assert _contents(root) == one_good_run


def test_a_purge_killed_between_two_stores_is_finished_by_the_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, one_good_run: dict[str, bytes]
) -> None:
    class Killed(BaseException):
        pass

    for renames in range(4):
        root = _made(tmp_path / f"killed{renames}")
        purge = _purge_module()
        with monkeypatch.context() as patch:

            def kill(done: list[str], _name: str, at: int = renames) -> bool:
                if len(done) == at:
                    raise Killed
                return False

            _refuse_renames(patch, kill)
            with pytest.raises(Killed):
                purge.purge(root, PLAN, apply=True)
        purge.purge(root, PLAN, apply=True)
        assert _contents(root) == one_good_run, f"killed after {renames} renames"


def test_a_plan_cannot_name_annotations_directly(tmp_path: Path, monkeypatch, capsys) -> None:
    purge = _purge_module()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"message_annotations": ["x"]}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["purge_records.py", "--plan", str(plan), "--root", str(tmp_path)])
    assert purge.main() == 2 and "unknown store" in capsys.readouterr().out
