"""Today's rows of every "your data" store load with zero skipped rows (data-safety.md).

The fixtures come from scripts/data_compat_fixtures.py. A format change that cannot read
them fails here, before any person's old rows drop out of the screen.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Optional

import pytest

from sai.changes import SOURCE_IMPORTED, ChangeLogStore, record_change
from sai.jsonl_store import read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.runtime import data_compat, letter
from sai.runtime.about_you import READING_ENABLED, AboutYouRepository
from sai.runtime.capture import CaptureStore
from sai.runtime.letter import LetterStore
from sai.runtime import server as srv
from tests.test_reset_context_workspace import _serve

FIXTURES = Path(__file__).parent / "fixtures" / "data_compat"
LOCALES = Path(__file__).parent.parent / "ui" / "src" / "locales"
#: Fixture name -> the fields its store keeps; the writer's other fields are checked in _fresh.
KEEPS_ONLY = {"about_you_settings.jsonl": ("tenant_id", "key", "value")}
WS, SECOND = "workspace.local-default", "workspace.fixture-second"


def _kept(core) -> dict[str, tuple[list[dict[str, Any]], Callable[[dict[str, Any]], Any]]]:
    """Fixture name -> (what the store kept, through its own write shape; the field(s) naming one row)."""
    c = core
    safe = lambda objs: [o.to_safe_dict() for o in objs]  # noqa: E731
    by_id = lambda r: r.get("id")  # noqa: E731
    settings = copy.copy(c.router.settings)
    settings.path = Path(tempfile.mkdtemp()) / "providers.json"
    settings.workspace_id = settings.file_workspace_id  # the Workspace the store read from the file
    settings._persist()
    if settings.chain_saved():  # the stored chain is a plain dict: save what get_chain() reads back from it
        settings.update_chain(**settings.get_chain())
    return {
        "conversations-threads.jsonl": (safe(c.conversations._threads.values()), by_id),
        "conversations-messages.jsonl": (safe(c.conversations._messages.values()), by_id),
        # the write path is scrub_secrets(asdict(item)): to_safe_dict adds a read-time label
        "personal_context.jsonl": ([scrub_secrets(asdict(i)) for i in c.personal_context._current.values()], by_id),
        "about_you.jsonl": ([asdict(v) for v in c.about_you._latest.values()], lambda r: r.get("tenant_id")),
        "about_you_settings.jsonl": ([{"tenant_id": ws, "key": k, "value": v} for (ws, k), v in c.about_you._settings.items()],
                                     lambda r: (r.get("tenant_id"), r.get("key"))),
        "portrait.jsonl": ([c.portrait.store.latest(c.workspace_id).row()], lambda r: r.get("tenant_id")),
        "portrait+runs.jsonl": ([r.row() for r in c.portrait.store.runs(c.workspace_id)], lambda r: (r.get("at"), r.get("version_id"))),
        "highlights.jsonl": ([e.to_dict() for e in c.excerpts._current.values()], by_id),
        "memory.jsonl": (safe(c.memory._by_id.values()), by_id),
        "outcomes.jsonl": (safe(c.outcomes._by_id.values()), by_id),
        "reviews.jsonl": (safe(c.reviews._by_id.values()), by_id),
        "proposals.jsonl": (safe(c.proposals._by_id.values()), by_id),
        "narratives.jsonl": (safe(c.narratives._latest.values()), lambda r: (r.get("workspace_id"), r.get("category"))),
        "skills.jsonl": ([s.to_dict() for s in c.skills._current.values()], by_id),
        "regions.jsonl": (safe(c.domain_candidates._current.values()), by_id),
        "placements.jsonl": (safe(c.domain_placements._current.values()), by_id),
        "region_signals.jsonl": (safe(c.world.domain_signals._current.values()), by_id),
        "growth_candidates.jsonl": (safe(c.growth.candidates._by_id.values()), by_id),
        "growth_events.jsonl": (safe(c.growth.growth._events), by_id),
        "source_aliases.jsonl": ([asdict(a) for a in c.source_aliases._history], lambda r: r.get("alias_id")),
        "provider_settings.json": ([json.loads(settings.path.read_text("utf-8"))], lambda r: 0),
    }


def _fresh(core) -> dict[str, dict[str, Any]]:
    """Fixture name -> one row written now by a store that hands its rows to readers as stored dicts.
    Its reader sees whatever a row holds, so the check is that today's writer still writes every old field."""
    c, ws = core, core.workspace_id
    change = record_change(SOURCE_IMPORTED, subject_kind="source", subject_id="s", summary="s", refs=["r"], tenant_id=ws)
    letter.today_letter(tenant_id=ws, offset_minutes=0, writer=lambda s, p: (None, "no_model", {}), context=[],
                        tally=letter.store_tally(c), retry=True)
    rows, _ = read_jsonl_safe(LetterStore().path)
    shelf = c.library._append(next(r["source_id"] for r in c.library._rows()), by="owner", reason="r", title="t",
                              withdrawn=True)
    capture = CaptureStore(persist_dir=Path(tempfile.mkdtemp()))
    capture.complete(ws, capture.new_code(ws)["code"], "chrome-extension://" + "a" * 32)
    about_you = AboutYouRepository(persist_dir=Path(tempfile.mkdtemp()))
    about_you.set_setting(ws, READING_ENABLED, False)
    return {"changes.jsonl": change, "letters.jsonl": rows[-1], "shelves.jsonl": shelf,
            "about_you_settings.jsonl": read_jsonl_safe(about_you.settings_path())[0][0],
            # one top-level key per Workspace, each holding one pairing
            "extension_pairing.json": next(iter(capture._read(capture._dir / "pairing.json").values()))}


def _on_disk(core) -> dict[str, list[dict[str, Any]]]:
    out = {}
    for files, _count in data_compat.STORES.values():
        for name, path in files(core).items():
            out[name] = [json.loads(path.read_text("utf-8"))] if name.endswith(".json") else read_jsonl_safe(path)[0]
    return out


def round_trip_mismatches(core, only: Optional[set[str]] = None) -> list[str]:
    """Every key of every row on disk comes back with the same value from what the store kept.

    A store keeps the latest row per id, so only that row is compared. Values go through
    json.dumps(default=str), as the write paths do; nothing else is normalized. `only` limits the check
    to those fixture names, and to rows a store keeps (no fresh write).
    """
    disk, kept, fresh = _on_disk(core), _kept(core), _fresh(core) if only is None else {}
    problems = []
    for name, rows in disk.items():
        if only is not None and name not in only:
            continue
        if name in fresh:
            written = fresh[name]
            for row in rows:
                for key in row:
                    if name == "extension_pairing.json":
                        problems += [f"{name}: {key}.{k} is not written any more"
                                     for k in row[key] if k not in written]
                    elif key not in written:
                        problems.append(f"{name}: {key} is not written any more")
            if name not in kept:
                continue
        stored, ident = kept[name]
        fields = KEEPS_ONLY.get(name)
        stored_by = {ident(r): json.loads(json.dumps(r, default=str)) for r in stored}
        for want in {ident(r): r for r in rows}.values():
            got = stored_by.get(ident(want))
            if got is None:
                problems.append(f"{name}: row {ident(want)} did not load")
                continue
            problems += [f"{name}: {ident(want)}.{k} came back as {got.get(k, '<missing>')!r}"
                         for k, v in want.items() if (fields is None or k in fields) and (k not in got or got[k] != v)]
    return problems


def _core_with_fixtures():
    core = srv._build_core(True)
    for files, _count in data_compat.STORES.values():
        for name, path in files(core).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIXTURES / name, path)
    return srv._build_core(True), core


@pytest.mark.parametrize("key", sorted(data_compat.STORES))
def test_each_store_has_a_fixture_with_rows(key: str) -> None:
    files, _count = data_compat.STORES[key]
    for name in files(srv._build_core(True)):
        assert (FIXTURES / name).read_bytes().strip(), f"{name} is empty"


def test_todays_rows_load_with_zero_skips() -> None:
    core, _ = _core_with_fixtures()
    counts = {key: count(core) for key, (_files, count) in data_compat.STORES.items()}
    assert counts == dict.fromkeys(data_compat.STORES, 0)
    assert data_compat.skipped(core) == {}
    assert len(core.conversations._messages) == 40


def test_todays_rows_come_back_with_every_field() -> None:
    # A renamed field often loads as its default with 0 skipped: only a round trip shows the loss.
    core, _ = _core_with_fixtures()
    assert round_trip_mismatches(core) == []


def test_each_workspace_reads_only_its_own_rows() -> None:
    # A reader that renames workspace_id or tenant_id falls back to the default Workspace:
    # the second Workspace's rows then read as the default's, with 0 skipped.
    _core_with_fixtures()
    changes = read_jsonl_safe(ChangeLogStore().path)[0]
    letters = read_jsonl_safe(LetterStore().path)[0]
    assert {r["tenant_id"] for r in changes} == {r["tenant_id"] for r in letters} == {WS, SECOND}
    for ws in (WS, SECOND):
        mine = sorted((r for r in changes if r["tenant_id"] == ws), key=lambda r: r["at"])
        assert [r["id"] for r in ChangeLogStore().query(tenant_id=ws)["changes"]] == [r["id"] for r in mine]
        assert LetterStore().rows(ws) == [r for r in letters if r["tenant_id"] == ws]


def test_the_second_workspace_reads_its_own_rows_back(monkeypatch) -> None:
    # A store with one file per Workspace (second-<name>) never shows a reader that falls back to the default id
    # on the default Workspace's file alone.
    _core_with_fixtures()
    monkeypatch.setenv("SAI_WORKSPACE_ID", SECOND)
    first = srv._build_core(True)
    own = {n for files, _count in data_compat.STORES.values() for n in files(first)
           if (FIXTURES / f"second-{n}").is_file()}
    for files, _count in data_compat.STORES.values():
        for name, path in files(first).items():
            if name in own:
                shutil.copyfile(FIXTURES / f"second-{name}", path)
    core = srv._build_core(True)
    assert own == {"portrait.jsonl", "portrait+runs.jsonl"}
    assert data_compat.skipped(core) == {}
    assert round_trip_mismatches(core, own) == []


def test_a_broken_message_line_shows_on_settings(monkeypatch) -> None:
    core, first = _core_with_fixtures()
    with first.conversations._messages_file().open("a", encoding="utf-8") as f:
        f.write("not json\n")
    core = srv._build_core(True)
    assert len(core.conversations._messages) == 40  # the other messages still load
    httpd, base = _serve(monkeypatch, core)
    try:
        with urllib.request.urlopen(f"{base}/v1/settings/data-skips") as resp:
            body = json.loads(resp.read())
    finally:
        httpd.shutdown()
    assert body == {"ok": True, "skipped": {"conversations": 1}, "kept": {}}


@pytest.mark.parametrize("name, key, line", [
    ("about_you.jsonl", "about_you", "not json"),
    ("about_you.jsonl", "about_you", '{"tenant_id": "workspace.local-default", "markdown": 5}'),
    ("about_you_settings.jsonl", "about_you", '{"tenant_id": "workspace.local-default", "key": "reading_enabled", "value": "no"}'),
    ("portrait.jsonl", "portrait", "not json"),
    ("portrait.jsonl", "portrait", '{"id": "por_x"}'),
    ("portrait+runs.jsonl", "portrait", '{"tenant_id": "workspace.local-default"}'),
])
def test_a_row_the_note_or_portrait_cannot_use_shows_on_settings(name: str, key: str, line: str) -> None:
    _core, first = _core_with_fixtures()
    paths = {n: p for files, _count in data_compat.STORES.values() for n, p in files(first).items()}
    with paths[name].open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    assert data_compat.skipped(srv._build_core(True)) == {key: 1}


@pytest.mark.parametrize("locale", ["zh-TW", "en"])
def test_every_store_has_a_settings_label(locale: str) -> None:
    labels = json.loads((LOCALES / locale / "saiSetup.json").read_text("utf-8"))["dataSkips"]["stores"]
    assert sorted(data_compat.STORES) == sorted(labels)


def test_unreadable_settings_file_counts_as_one() -> None:
    core = srv._build_core(True)
    core.router.settings.path.parent.mkdir(parents=True, exist_ok=True)
    core.router.settings.path.write_text("{not json", encoding="utf-8")
    assert data_compat.skipped(srv._build_core(True)) == {"provider_settings": 1}


def _kept_copies(path: Path) -> list[Path]:
    return sorted(path.parent.glob(path.name + ".*.unreadable"))


def test_saving_settings_keeps_the_unreadable_file(monkeypatch) -> None:
    path = srv._build_core(True).router.settings.path
    path.parent.mkdir(parents=True, exist_ok=True)
    broken = b'{"providers": {"qwen": {"model": "qwen-plus"}'
    path.write_bytes(broken)
    core = srv._build_core(True)
    core.router.settings.update("qwen", enabled=True)
    assert [p.read_bytes() for p in _kept_copies(path)] == [broken]
    assert json.loads(path.read_text("utf-8"))["providers"]["qwen"] == {"enabled": True}
    restarted = srv._build_core(True)  # a second start with the saved file adds no copy
    assert len(_kept_copies(path)) == 1
    # The saved file loads again, and Settings still points at the old bytes.
    assert data_compat.skipped(restarted) == {}
    assert data_compat.kept(restarted) == {"provider_settings": str(_kept_copies(path)[0])}
    httpd, base = _serve(monkeypatch, core)
    try:
        with urllib.request.urlopen(f"{base}/v1/settings/data-skips") as resp:
            body = json.loads(resp.read())
    finally:
        httpd.shutdown()
    assert body == {"ok": True, "skipped": {"provider_settings": 1},
                    "kept": {"provider_settings": str(_kept_copies(path)[0])}}


@pytest.mark.parametrize("broken", [b'{"providers": {"qwen": 5}}', b'{"providers": {}, "read_now": 5}'])
def test_settings_of_the_wrong_shape_start_sai_and_are_kept(broken: bytes) -> None:
    path = srv._build_core(True).router.settings.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(broken)
    core = srv._build_core(True)  # TypeError while loading must not stop Sai
    assert data_compat.skipped(core) == {"provider_settings": 1}
    core.router.settings.update("qwen", enabled=True)
    assert [p.read_bytes() for p in _kept_copies(path)] == [broken]


def test_a_save_that_cannot_keep_the_unreadable_file_answers_with_a_reason(monkeypatch) -> None:
    path = srv._build_core(True).router.settings.path
    path.parent.mkdir(parents=True, exist_ok=True)
    broken = b'{"providers": {'
    path.write_bytes(broken)
    monkeypatch.setattr("sai.models.provider_settings.keep_unreadable", lambda _path: None)
    httpd, base = _serve(monkeypatch, srv._build_core(True))
    req = urllib.request.Request(f"{base}/v1/settings/read-now", data=json.dumps({"youtube_model_transcript": False}).encode(),
                                 headers={"Origin": "http://localhost:5173", "Content-Type": "application/json"}, method="POST")
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req)
        assert err.value.code == 500
        assert json.loads(err.value.read()) == {"ok": False, "error": "settings_not_saved", "reason": "unreadable_file_not_kept"}
    finally:
        httpd.shutdown()
    assert path.read_bytes() == broken


def test_a_refused_save_leaves_the_settings_as_they_were(monkeypatch, tmp_path: Path) -> None:
    from sai.models.provider_settings import ProviderSettingsStore, UnreadableNotKept

    path = tmp_path / "providers.json"
    path.write_bytes(b'{"providers": {')
    monkeypatch.setattr("sai.models.provider_settings.keep_unreadable", lambda _path: None)
    store = ProviderSettingsStore(path)
    with pytest.raises(UnreadableNotKept):
        store.update("qwen", model="qwen-plus-latest", enabled=True)
    with pytest.raises(UnreadableNotKept):
        store.update_read_now(youtube_model_transcript=True)
    with pytest.raises(UnreadableNotKept):
        store.update_research_search(workspace_id=WS, allowed=True)
    assert (store.get("qwen"), store.get_read_now(), store.research_search_allowed(WS)) == ({}, {}, False)
    monkeypatch.setattr("sai.models.provider_settings.keep_unreadable", lambda _path: tmp_path / "kept")
    store.update_read_now(youtube_model_transcript=False)
    assert ProviderSettingsStore(path).get_read_now() == {"youtube_model_transcript": False}


def test_a_refused_save_does_not_erase_a_save_that_waited_for_it(tmp_path: Path) -> None:
    import threading

    from sai.models.provider_settings import ProviderSettingsStore

    store = ProviderSettingsStore(tmp_path / "providers.json")
    real_write, lock = store._write, store._persist_lock
    a_writing, b_waiting = threading.Event(), threading.Event()

    class Spy:  # tells A when B reaches the lock
        def __enter__(self):
            if threading.current_thread().name == "B":
                b_waiting.set()
            lock.acquire()

        def __exit__(self, *exc):
            lock.release()

    def a_write() -> None:
        if threading.current_thread().name == "A":
            a_writing.set()
            assert b_waiting.wait(5)
            raise OSError("disk full")
        real_write()

    store._persist_lock, store._write = Spy(), a_write
    out: dict = {}

    def a() -> None:
        with pytest.raises(OSError):
            store.update("qwen", model="qwen-plus-latest")

    ta = threading.Thread(target=a, name="A")
    tb = threading.Thread(target=lambda: out.update(b=store.update_reflex(jev_shadow=True)), name="B")
    ta.start()
    assert a_writing.wait(5)
    tb.start()
    ta.join(5)
    tb.join(5)
    assert out["b"] == {"jev_shadow": True}
    assert store.get_reflex() == {"jev_shadow": True} and store.get("qwen") == {}
    assert ProviderSettingsStore(tmp_path / "providers.json").get_reflex() == {"jev_shadow": True}


def test_one_kept_copy_that_cannot_be_looked_up_does_not_hide_the_other() -> None:
    path = srv._build_core(True).router.settings.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'{"providers": {')
    core = srv._build_core(True)
    core.capture = None  # its lookup raises
    assert data_compat.kept(core) == {"provider_settings": str(_kept_copies(path)[0])}


def test_pairing_keeps_the_unreadable_pairing_file(tmp_path: Path) -> None:
    broken = b'{"ws": {"token_sha256": "ab'
    (tmp_path / "pairing.json").write_bytes(broken)
    capture = CaptureStore(persist_dir=tmp_path)
    code = capture.new_code("ws")["code"]
    capture.complete("ws", code, "chrome-extension://" + "a" * 32)
    assert [p.read_bytes() for p in _kept_copies(tmp_path / "pairing.json")] == [broken]
    assert capture.kept_aside == _kept_copies(tmp_path / "pairing.json")[0]


def test_a_store_that_cannot_be_counted_does_not_hide_the_others(monkeypatch) -> None:
    core, first = _core_with_fixtures()
    with first.conversations._messages_file().open("a", encoding="utf-8") as f:
        f.write("not json\n")

    def raises(_core):
        raise OverflowError("date value out of range")

    monkeypatch.setitem(data_compat.STORES, "changes", (data_compat.STORES["changes"][0], raises))
    assert data_compat.skipped(srv._build_core(True)) == {"conversations": 1, "changes": 1}
