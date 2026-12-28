"""SAI-780: 「只處理之後加入的來源」 leaves out a source whose import began before the consent, whatever step the import
was at. The consent is given at each step, while the import goes on and when it stops there and the next start ends it."""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from sai.connectors.gdrive import adapter as drive_adapter
from sai.connectors.youtube import YouTubeAdapter
from sai.knowledge import auto_growth, standing_grant
from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import server as srv
from sai.runtime import staged_activation
from sai.runtime.routes import collections as routes
from sai.runtime.routes import gdrive
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_auto_growth import Model, drain, http, turn_on, use
from tests.knowledge.test_intake_collection import by_path, post, put
from tests.knowledge.test_lib_grant_chain_001 import _router
from tests.test_audit_corr_001 import _serve
from tests.test_gdrive_connector import DOC_ID, _drive_env, _req, _signed_in, served
from tests.test_living_002c import VIDEO_ID, fake_youtube_client, gemini_provider

__all__ = ["_drive_env", "served"]

LATER_ID = "1LaterFileIdAbcdefghijk"


class Organiser(Model):
    """Also answers the organise request: no region fits."""

    def generate_request(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        if '"proposals"' not in (req.system or ""):
            return super().generate_request(req, model)
        return ModelResponse(text='{"proposals": []}', provider=self.name, model=model or self.model, status="ok")


def ready(core: Any) -> None:
    core.growth.enabled = True
    use(core, _router())
    core.router.providers["qwen"] = Organiser("qwen", "qwen-a")
    core.router.providers["local_openai_compatible"] = Organiser("local_openai_compatible", "other-1")


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Any]:
    httpd, core, url = _serve(tmp_path)
    ready(core)
    yield core, url
    httpd.shutdown()
    core.auto_growth.release()


def consent(core: Any, include: str = "new") -> None:
    """The person's consent, from the thread of the import: a request to the server could wait for the import's locks."""
    core.auto_growth.from_person(via="POST /v1/library/grants", include=include)


def before(patch: pytest.MonkeyPatch, owner: Any, name: str, act: Callable[[], None]) -> None:
    """Runs `act` once, right before the step `name`."""
    real = getattr(owner, name)
    done: list[bool] = []

    def step(*args: Any, **kw: Any) -> Any:
        if not done:
            done.append(True)
            act()
        return real(*args, **kw)

    patch.setattr(owner, name, step)


def ends(*_args: Any, **_kw: Any) -> Any:
    raise OSError("the program stopped")


def sent(core: Any) -> Counter[tuple[str, str]]:
    """How often each step sent each source."""
    file = core.auto_growth.file
    rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()] if file.exists() else []
    out: Counter[tuple[str, str]] = Counter()
    for row in rows:
        if row["type"] == "send":
            step, _, sid = row["item"].partition(":")
            out.update((step, source) for source in row.get("source_ids") or [sid])
    return out


def steps_of(core: Any, sid: str) -> dict[str, int]:
    return {step: n for (step, source), n in sorted(sent(core).items()) if source == sid}


def record(case: list[Any], held: dict[str, int], later: dict[str, int]) -> None:
    if out := os.environ.get("SAI780_SENDS"):
        with open(out, "a", encoding="utf-8") as file:
            file.write(json.dumps({"case": case, "import at the consent": held, "import after it": later}) + "\n")


ONCE = {"growth": 1, "organize": 1, "refine": 1}


def new_collection(base: str) -> str:
    return str(post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"])


def add_file(core: Any, base: str, name: str, cid: str = "") -> str:
    cid = cid or new_collection(base)
    assert put(base, cid, name, f"{name}的筆記。\n".encode())[0] == 201
    post(base, f"/v1/collections/{cid}/inventory", {})
    return f"source.ingest.{by_path(core.collections.get(cid, core.workspace_id))[name]['run_id']}"


LOCAL: dict[str, Callable[[Any], tuple[Any, str]]] = {
    "files are read": lambda core: (core.collections, "_stage"),
    "before Knowledge": lambda _core: (routes, "_promote"),
    "Knowledge not read again": lambda _core: (routes, "still_wanted"),
    "before the Library row": lambda _core: (routes, "_shelve_activated"),
    "before the queue": lambda core: (core.auto_growth, "on_activated"),
    "at the lock of the queue": lambda core: (core.auto_growth, "_locked"),
    "queued": lambda core: (core.collections, "mark_activated"),
}
LOCAL_CASES = [
    (step, stop, earlier)
    for step in ["collection made", "files uploaded", *LOCAL]
    for stop in (False, True)
    for earlier in (False, True)
    if not (step == "at the lock of the queue" and stop)
]


@pytest.mark.parametrize(("step", "stop", "earlier"), LOCAL_CASES)
def test_a_file_whose_import_began_before_the_consent_is_not_sent(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str, stop: bool, earlier: bool
) -> None:
    """`stop`: the program ends before the queue, or before the mark, and the next start goes on. `earlier`: an older
    consent was on when the import began."""
    core, base = server
    if earlier:
        consent(core)
    cid = new_collection(base)
    if step == "collection made":
        consent(core)
    assert put(base, cid, "早.txt", "早的筆記。\n".encode())[0] == 201
    if step == "files uploaded":
        consent(core)
    with monkeypatch.context() as patch:
        if stop:
            patch.setattr(core.collections, "mark_activated", ends)
            if step != "queued":
                patch.setattr(core.auto_growth, "on_activated", ends)
        if step in LOCAL:
            before(patch, *LOCAL[step](core), lambda: consent(core))
        routes._on_arrival(core, cid, core.collections.inventory(cid, core.workspace_id))
    if core.auto_growth.grant() is None:
        consent(core)
    [item] = core.collections.get(cid, core.workspace_id)["items"]
    check_one_held_one_sent(
        core,
        base,
        f"source.ingest.{item['run_id']}",
        lambda: add_file(core, base, "晚.txt"),
        ["file", step, stop, earlier],
    )
    assert core.collections.unfinished(core.workspace_id) == []


def check_one_held_one_sent(core: Any, base: str, early: str, add: Callable[[], str], case: list[Any]) -> None:
    for _ in range(2):
        assert activate_staged(core) is True
    later = add()
    drain(core)
    assert activate_staged(core) is True
    drain(core)
    record(case, steps_of(core, early), steps_of(core, later))
    assert steps_of(core, early) == {}
    assert steps_of(core, later) == ONCE
    shown = http("GET", f"{base}/v1/library/sources/{early}")[1]["source"]
    assert shown["active"] is True and {s["state"] for s in shown["auto_growth"].values()} <= {None, "skipped"}


DRIVE: dict[str, Callable[[Any], tuple[Any, str]]] = {
    "Google is asked": lambda _core: (drive_adapter.DriveAdapter, "fetch"),
    "the file is read": lambda _core: (drive_adapter, "run_ingestion"),
    "the import is recorded": lambda _core: (gdrive, "keep_original"),
    "before Knowledge": lambda _core: (gdrive, "_promote"),
    "Knowledge not read again": lambda _core: (gdrive, "still_wanted"),
    "before the Library row": lambda _core: (gdrive, "_shelve_activated"),
    "before the queue": lambda core: (core.auto_growth, "on_activated"),
    "at the lock of the queue": lambda core: (core.auto_growth, "_locked"),
}
DRIVE_CASES = [
    (step, stop, earlier)
    for step in DRIVE
    for stop in (False, True)
    for earlier in (False, True)
    if not (step == "at the lock of the queue" and stop)
]


def drive_ready(served: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    base, auth, _oauth, core = served
    ready(core)
    _signed_in(base, auth)
    adapter = srv._gdrive_adapter(core)
    monkeypatch.setattr(staged_activation, "DriveAdapter", lambda *_a, **_kw: adapter)
    adapter.client.add(LATER_ID, drive_adapter.GOOGLE_DOC, "# 晚\n\n晚的筆記。".encode(), name="晚")
    return core, base


def pick(base: str, file_id: str, **more: Any) -> str:
    _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": file_id, **more})
    rows = _req("GET", f"{base}/v1/connectors/gdrive/status")[1]["imports"]
    return next(f"source.ingest.{r['run_id']}" for r in rows if r["external_id"] == file_id)


@pytest.mark.parametrize(("step", "stop", "earlier"), DRIVE_CASES)
def test_a_drive_file_whose_import_began_before_the_consent_is_not_sent(
    served: Any, monkeypatch: pytest.MonkeyPatch, step: str, stop: bool, earlier: bool
) -> None:
    core, base = drive_ready(served, monkeypatch)
    if earlier:
        consent(core)
    with monkeypatch.context() as patch:
        if stop:
            patch.setattr(core.auto_growth, "on_activated", lambda _ids: None)
        before(patch, *DRIVE[step](core), lambda: consent(core))
        early = pick(base, DOC_ID)
    if core.auto_growth.grant() is None:
        consent(core)
    check_one_held_one_sent(core, base, early, lambda: pick(base, LATER_ID), ["Drive", step, stop, earlier])


@pytest.mark.parametrize("consent_first", [True, False])
def test_a_drive_import_that_stopped_between_its_two_queue_rows(
    served: Any, monkeypatch: pytest.MonkeyPatch, consent_first: bool
) -> None:
    """The consent of the import: the start adds the missing row, and each row is sent once. A consent after the stop:
    neither is sent."""
    core, base = drive_ready(served, monkeypatch)
    consent(core)
    real = core.auto_growth._set
    rows: list[Any] = []
    with monkeypatch.context() as patch:
        patch.setattr(core.auto_growth, "_set", lambda *a, **kw: ends() if rows else rows.append(real(*a, **kw)))
        early = pick(base, DOC_ID)
    assert [i["step"] for i in core.auto_growth.queue().pending()] == ["growth"]
    if not consent_first:
        consent(core)
    for _ in range(2):
        assert activate_staged(core) is True
    drain(core)
    assert steps_of(core, early) == (ONCE if consent_first else {})


def test_a_drive_file_picked_before_the_consent_with_others_is_not_sent(
    served: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page imports the picked files one after the other, each with the consent of the pick."""
    core, base = drive_ready(served, monkeypatch)
    monkeypatch.setenv("GOOGLE_DRIVE_API_KEY", "AIza-test")
    monkeypatch.setenv("GOOGLE_DRIVE_APP_ID", "123456")
    picked = _req("POST", f"{base}/v1/connectors/gdrive/picker", {})[1]
    consent(core)
    early = pick(base, DOC_ID, consent=picked.get("consent"))
    check_one_held_one_sent(core, base, early, lambda: pick(base, LATER_ID), ["Drive", "waits in the pick"])


def held_import(core: Any, base: str, monkeypatch: pytest.MonkeyPatch, name: str) -> str:
    """An import that ended before Knowledge. The next start goes on with it."""
    with monkeypatch.context() as patch:
        patch.setattr(routes, "_promote", ends)
        return add_file(core, base, name)


def change_provider(core: Any, base: str) -> None:
    old = core.auto_growth.grant()
    first = "qwen" if old["provider"] != "qwen" else "local_openai_compatible"
    other = "qwen" if first != "qwen" else "local_openai_compatible"
    assert post(base, "/v1/providers/chain", {"order": [first, other]})[0] == 200
    assert core.auto_growth.grant()["id"] != old["id"] and core.auto_growth.grant()["provider"] == first


def test_the_choice_holds_when_sai_writes_the_consent_again(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    early = held_import(core, base, monkeypatch, "早.txt")
    consent(core)
    between = held_import(core, base, monkeypatch, "中間.txt")
    for _ in range(2):
        change_provider(core, base)
    assert activate_staged(core) is True
    drain(core)
    assert steps_of(core, early) == {} and steps_of(core, between) == ONCE


def test_also_the_older_sources_holds_when_sai_writes_the_consent_again(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The source was refined under an earlier consent, and no model was asked for its region yet."""
    core, base = server
    consent(core)
    with monkeypatch.context() as patch:
        patch.setattr(core.auto_growth, "_queue_organize", lambda: None)
        early = add_file(core, base, "早.txt")
        drain(core)
    assert steps_of(core, early) == {"growth": 1, "refine": 1}
    consent(core, "all")
    change_provider(core, base)
    drain(core)
    assert steps_of(core, early) == ONCE


@pytest.mark.parametrize("include", ["waiting", "all"])
@pytest.mark.parametrize("step", ["before Knowledge", "before the queue"])
def test_the_other_two_choices_send_the_import_that_runs(
    server: Any, monkeypatch: pytest.MonkeyPatch, step: str, include: str
) -> None:
    core, base = server
    with monkeypatch.context() as patch:
        before(patch, *LOCAL[step](core), lambda: consent(core, include))
        early = add_file(core, base, "早.txt")
    drain(core)
    assert {"growth": 1, "refine": 1}.items() <= steps_of(core, early).items()


def test_a_consent_from_before_this_field_goes_on_with_what_is_imported_now(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Which consent an import from before the field began under is not known, so it is not sent."""
    core, base = server
    turn_on(base)
    early = held_import(core, base, monkeypatch, "早.txt")
    path = core.library_jobs.grants_file
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    path.write_text("".join(json.dumps({**r, "consent": None}) + "\n" for r in rows), encoding="utf-8")
    for state in core.collections.root.glob("state/*.json"):
        state.write_text(state.read_text(encoding="utf-8").replace('"consent"', '"other"'), encoding="utf-8")
    for bundle in core.collections.staging_root.glob("*/staged_bundle.yaml"):
        bundle.write_text(bundle.read_text(encoding="utf-8").replace("import_consent", "other"), encoding="utf-8")
    core.library._cache.clear()
    check_one_held_one_sent(core, base, early, lambda: add_file(core, base, "晚.txt"), ["file", "older rows"])


def refused_in_flight(core: Any, act: Callable[[], None]) -> None:
    """The next request goes out, `act` runs while it is out, and the provider refuses it."""
    provider = core.router.providers[core.auto_growth.grant()["provider"]]
    provider.errors, provider.before = ["RATE_LIMITED"], act
    assert core.auto_growth.run_next() is True
    provider.before = None
    core.auto_growth._hold = None


@pytest.mark.parametrize("change", [False, True])
@pytest.mark.parametrize("first", ["new", "all"])
def test_an_older_source_whose_request_is_refused_after_the_consent_is_not_sent_again(
    server: Any, first: str, change: bool
) -> None:
    """`change`: the first provider changes as well before the refusal, so Sai has written the grant again."""
    core, base = server
    consent(core, first)
    early = add_file(core, base, "早.txt")

    def act() -> None:
        consent(core)
        if change:
            change_provider(core, base)

    refused_in_flight(core, act)
    drain(core)
    assert steps_of(core, early) == {"growth": 1}
    later = add_file(core, base, "晚.txt")
    drain(core)
    assert steps_of(core, later) == ONCE and steps_of(core, early) == {"growth": 1}


def test_a_source_of_the_same_consent_goes_on_with_the_new_provider(server: Any) -> None:
    core, base = server
    consent(core)
    later = add_file(core, base, "晚.txt")
    refused_in_flight(core, lambda: change_provider(core, base))
    drain(core)
    assert steps_of(core, later) == {**ONCE, "growth": 2}


def test_a_later_source_gets_its_region_after_the_provider_changed(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Growth and refining were done before the change. Only the organise request is left."""
    core, base = server
    early = add_file(core, base, "早.txt")
    consent(core)
    with monkeypatch.context() as patch:
        patch.setattr(core.auto_growth, "_queue_organize", lambda: None)
        later = add_file(core, base, "晚.txt")
        drain(core)
    change_provider(core, base)
    drain(core)
    assert steps_of(core, later) == ONCE and steps_of(core, early) == {}


@pytest.mark.parametrize("provider_changes", [False, True])
def test_a_clock_that_was_behind_at_the_consent_does_not_send_an_older_source_for_its_region(
    server: Any, monkeypatch: pytest.MonkeyPatch, provider_changes: bool
) -> None:
    core, base = server
    consent(core)
    with monkeypatch.context() as patch:
        patch.setattr(core.auto_growth, "_queue_organize", lambda: None)
        sid = add_file(core, base, "x.txt")
        drain(core)
    routes.turn_off(core, sid)
    now = auto_growth._now
    with monkeypatch.context() as patch:
        patch.setattr(auto_growth, "_now", lambda: now() - timedelta(hours=1))
        consent(core)
    if provider_changes:
        change_provider(core, base)
    routes.turn_on(core, sid)
    drain(core)
    assert steps_of(core, sid) == {"growth": 1, "refine": 1}


@pytest.mark.parametrize("off_at_the_consent", [False, True])
def test_an_older_source_turned_on_again_is_not_sent(server: Any, off_at_the_consent: bool) -> None:
    core, base = server
    early = add_file(core, base, "早.txt")
    if off_at_the_consent:
        routes.turn_off(core, early)
    consent(core)
    later = add_file(core, base, "晚.txt")
    for sid in (early, later):
        routes.turn_off(core, sid)
        routes.turn_on(core, sid)
    drain(core)
    assert steps_of(core, early) == {} and steps_of(core, later) == ONCE


def test_a_grant_sai_wrote_before_the_choice_was_kept_counts_as_new_sources_only(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    early = held_import(core, base, monkeypatch, "早.txt")
    consent(core)
    change_provider(core, base)
    path = core.library_jobs.grants_file
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    path.write_text("".join(json.dumps({**r, "consent": None}) + "\n" for r in rows), encoding="utf-8")
    assert core.auto_growth.grant()["include"] == "waiting"
    check_one_held_one_sent(core, base, early, lambda: add_file(core, base, "晚.txt"), ["file", "Sai's older grant"])


def test_a_held_drive_file_is_not_shelved_again_at_each_start(served: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = drive_ready(served, monkeypatch)
    with monkeypatch.context() as patch:
        before(patch, drive_adapter, "run_ingestion", lambda: consent(core))
        pick(base, DOC_ID)
    shelved: list[Any] = []
    monkeypatch.setattr(routes, "_shelve_activated", lambda _core, *bundles: shelved.append(bundles))
    assert activate_staged(core) is True
    assert shelved == []


def test_an_import_from_the_command_line_keeps_the_consent_it_began_under(
    server: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """scripts/ingest_knowledge.py and the YouTube command stage without a running Sai. The person activates later."""
    core, base = server
    monkeypatch.setattr(standing_grant, "default_workspace_root", lambda: core.knowledge.root)
    staging = core.collections.staging_root

    def staged(name: str) -> str:
        file = tmp_path / f"{name}.md"
        file.write_text(f"# {name}\n\n{name}的筆記。\n", encoding="utf-8")
        scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
        return run_ingestion(
            IngestionRequest(source_path=str(file), requested_destination_scope=scope), staging_root=staging
        ).run_id

    def video(name: str, while_it_is_written: Callable[[], None]) -> str:
        provider = gemini_provider(body={"output_text": f"{name}的逐字稿。"})
        real = provider.fetch

        def fetch(video_id: str) -> Any:
            while_it_is_written()
            return real(video_id)

        monkeypatch.setattr(provider, "fetch", fetch)
        youtube = YouTubeAdapter(fake_youtube_client(), cache_dir=tmp_path / name, staging_root=staging)
        run = youtube.import_video(VIDEO_ID, provider=provider).run
        assert run is not None
        return run.run_id

    early = [staged("早"), video("早片", lambda: consent(core))]
    later = [staged("晚"), video("晚片", lambda: None)]
    for run in early + later:
        assert post(base, f"/v1/knowledge/{run}/activate", {})[0] == 200
    drain(core)
    assert [steps_of(core, f"source.ingest.{run}") for run in early + later] == [{}, {}, ONCE, ONCE]
