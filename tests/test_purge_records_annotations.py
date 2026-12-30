"""scripts/purge_records.py also removes message annotations (RUNTIME-ANSWER-THEN-RELATE-001)."""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sai.attachments.store import replace_when_free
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
    """`refused(stores renamed so far, name of the store)` says which renames another program stops."""
    real = os.replace
    done: list[str] = []

    def replace(src, dst):
        store = Path(dst).suffix == ".jsonl"
        if store and refused(done, Path(dst).name):
            raise PermissionError(13, "another program has the file open", str(dst))
        real(src, dst)
        if store:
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


def _interrupt(patch: pytest.MonkeyPatch, purge, *, at: int, again: bool) -> list[str]:
    """Ctrl-C before line `at` of the purge and of the rename it uses, and before every later line if `again`."""
    sources = {purge.main.__code__.co_filename, replace_when_free.__code__.co_filename}
    lines: list[str] = []

    def trace(frame, event, _arg):
        if frame.f_code.co_filename not in sources:
            return None
        if event == "line":
            lines.append(f"{frame.f_code.co_name} line {frame.f_lineno}")
            if len(lines) == at or (again and len(lines) > at):
                signal.raise_signal(signal.SIGINT)
        return trace

    patch.setattr(purge, "require_runtime_stopped", lambda _port: None)
    sys.settrace(trace)
    return lines


@pytest.mark.parametrize(
    ("held", "again"),
    [
        ("nothing", False),
        ("the last store, for a moment", False),
        ("the last store, for a moment", True),
        ("each store, once two are changed", False),
    ],
)
def test_a_purge_interrupted_at_any_line_tells_what_it_changed_and_the_next_run_ends_like_one_good_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, one_good_run: dict[str, bytes], held: str, again: bool
) -> None:
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    purge = _purge_module()
    before = _contents(_made(tmp_path / "before"))
    wrong: list[str] = []
    finished = {tuple(one_good_run.values())}  # contents that a next run was seen to finish, so each is run once
    at = 0
    while True:
        at += 1
        root = _made(tmp_path / f"at{at}")
        tries: list[int] = []

        def refused(done: list[str], _name: str, tries: list[int] = tries) -> bool:
            if held.startswith("each"):
                return len(done) >= 2
            if held.startswith("the last") and len(done) == 3 and len(tries) < 6:
                tries.append(1)
                return True
            return False

        said = ""
        with monkeypatch.context() as patch:
            _refuse_renames(patch, refused)
            patch.setattr(time, "sleep", lambda _s: None)  # `refused` counts the tries, no time has to pass
            lines = _interrupt(patch, purge, at=at, again=again)
            try:
                purge.main(["--plan", str(plan_file), "--root", str(root), "--confirm"])
            except (SystemExit, KeyboardInterrupt) as exc:
                sys.settrace(None)
                told: BaseException | None = exc
                while told is not None:  # the traceback on the screen shows every one
                    said += f"{told}\n"
                    told = told.__context__
            finally:
                sys.settrace(None)
        printed = capsys.readouterr()
        said += printed.out + printed.err
        after = _contents(root)
        changed = {name for name in before if after[name] != before[name]}
        backups = {p.name: p for p in (root / "data").rglob("*.purge-backup")}
        if "\nremoved 4 row(s)" in said:
            named = set(before)
        else:
            named = {name.split(".jsonl.")[0] + ".jsonl" for name, p in backups.items() if str(p) in said}
        where = f"{lines[at - 1]}: " if len(lines) >= at else "no interrupt: "
        if named != changed:
            wrong.append(f"{where}changed {sorted(changed)}, named {sorted(named)}")
        if "The purge stopped" in said and ("No store was changed" in said) != (not changed):
            wrong.append(f"{where}{said}")
        if any(p.read_bytes() != before[name.split(".jsonl.")[0] + ".jsonl"] for name, p in backups.items()):
            wrong.append(f"{where}a backup is cut short")
        if list(root.rglob("*.tmp")):
            wrong.append(f"{where}a .tmp file is left")
        if tuple(after.values()) not in finished:
            purge.purge(root, PLAN, apply=True)
            capsys.readouterr()
            if _contents(root) == one_good_run:
                finished.add(tuple(after.values()))
            else:
                wrong.append(f"{where}the next run does not end like one good run")
        if len(lines) < at:
            break
        # Nothing is written before `_stops_noted`, and up to `_rewrite` every case is the one with nothing held.
        start = "_stops_noted " if held == "nothing" else "_rewrite "
        at = max(at, next((n for n, line in enumerate(lines) if line.startswith(start)), 0))
    assert at > 100, "the whole run was tried"
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("held", [False, True])
def test_a_stop_signal_after_the_purge_finds_the_message_already_out(tmp_path: Path, held: bool) -> None:
    """The first moment a stop signal can end the process is when its default handler is back."""
    root = _made(tmp_path / "root")
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(PLAN), encoding="utf-8")
    argv = ["--plan", str(plan_file), "--root", str(root), "--confirm", "--port", str(free_port())]
    code = f"""
import importlib.util, os, pathlib, signal
spec = importlib.util.spec_from_file_location("purge_records", {str(SCRIPT)!r})
purge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(purge)
real, rename, done = signal.signal, os.replace, []
def stop_at_once(number, handler):
    before = real(number, handler)
    if number == signal.SIGTERM and handler == signal.SIG_DFL:
        signal.raise_signal(number)
    return before
def refuse_after_two(src, dst):
    if str(dst).endswith(".jsonl"):
        if {held} and len(done) >= 2:
            raise PermissionError(13, "held", str(dst))
        done.append(dst)
    rename(src, dst)
signal.signal = stop_at_once
os.replace = pathlib.Path.replace = refuse_after_two
purge.main({argv!r})
print("the signal never came")
"""
    ran = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code], check=False, capture_output=True, encoding="utf-8", timeout=60
    )
    assert ran.returncode != 0 and "never came" not in ran.stdout, ran.stderr
    if held:
        assert "The purge stopped" in ran.stderr and "Changed, and not put back" in ran.stderr, ran.stdout
    else:
        assert "removed 4 row(s)" in ran.stdout, ran.stderr


def test_a_noted_stop_ends_the_purge_before_the_next_store(tmp_path: Path) -> None:
    root = _made(tmp_path / "root")
    before = _contents(root)
    with pytest.raises(SystemExit, match="No store was changed"):
        _purge_module().purge(root, PLAN, apply=True, stops=["SIGINT"])
    assert _contents(root) == before


def test_a_plan_cannot_name_annotations_directly(tmp_path: Path, monkeypatch, capsys) -> None:
    purge = _purge_module()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"message_annotations": ["x"]}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["purge_records.py", "--plan", str(plan), "--root", str(tmp_path)])
    assert purge.main() == 2 and "unknown store" in capsys.readouterr().out
