"""The broad handlers outside data/ code log, narrow or raise: a failure is no longer silent."""
from __future__ import annotations

import logging
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

pytestmark = pytest.mark.quick


def _logged(caplog, *parts: str) -> bool:
    return any(all(p in r.getMessage() for p in parts) for r in caplog.records)


def _reset_service(tmp_path):
    from sai.runtime.domain_candidate import DomainCandidateStore
    from sai.runtime.domain_placement import DomainPlacementStore
    from sai.runtime.domain_signal import DomainSignalStore
    from sai.runtime.personal_context import PersonalContextStore
    from sai.runtime.world_reset import PersonalWorldResetService

    return PersonalWorldResetService(
        workspace_id="workspace.local-default",
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        domain_signals=DomainSignalStore(persist=True, persist_dir=tmp_path / "world"),
        domain_candidates=DomainCandidateStore(persist=True, persist_dir=tmp_path / "world"),
        domain_placements=DomainPlacementStore(persist=True, persist_dir=tmp_path / "world"),
        snapshot_dir=tmp_path / "snapshots",
    )


def test_a_store_unreadable_after_the_reset_snapshot_is_a_reset_error(tmp_path, monkeypatch):
    from sai.runtime.world_reset import RESET_CONFIRM_VALUE, WorldResetError

    service = _reset_service(tmp_path)
    stores = (service.personal_context, service.domain_signals, service.domain_candidates,
              service.domain_placements)
    for i, each in enumerate(stores):
        each.file_path().parent.mkdir(parents=True, exist_ok=True)
        each.file_path().write_text(
            f'{{"id": "row-{i}", "workspace_id": "workspace.local-default"}}\n', encoding="utf-8")
    before = [each.file_path().read_bytes() for each in stores]
    store = service.domain_signals
    real, calls = store.raw_rows, []

    def raw_rows():
        calls.append(1)
        if len(calls) > 1:  # the snapshot reads it once, reset() reads it again
            raise PermissionError(13, "Permission denied")
        return real()

    monkeypatch.setattr(store, "raw_rows", raw_rows)
    with pytest.raises(WorldResetError, match="PermissionError.*no store was changed"):
        service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert [each.file_path().read_bytes() for each in stores] == before


def test_route_health_logs_a_corrupt_file_and_not_a_missing_one(tmp_path, caplog):
    from sai.models.route_health import RouteHealth

    with caplog.at_level(logging.WARNING, logger="sai.models.route_health"):
        RouteHealth(path=tmp_path / "missing.json")
        assert caplog.records == []
        corrupt = tmp_path / "route_health.json"
        corrupt.write_text("{not json", encoding="utf-8")
        RouteHealth(path=corrupt)
    assert _logged(caplog, "route_health.json", "JSONDecodeError"), caplog.text


def test_a_bundle_that_fails_to_load_is_logged(tmp_path, caplog):
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

    scope = tmp_path / "scope.a"
    scope.mkdir()
    (scope / "broken.yaml").write_text("id: [unclosed\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="sai.knowledge.workspace_store"):
        store = WorkspaceKnowledgeStore(persist=True, persist_dir=tmp_path)
    assert store._load_stats["skipped_files"] == 1
    assert _logged(caplog, "broken.yaml"), caplog.text


def _config_readers():
    from sai import paths
    from sai.cognition import growth_engine
    from sai.runtime import growth_service, librarian, read_now, world_router

    return [
        (growth_engine, "load_sai_config", growth_engine.require_quote_for_activated_source, False),
        (growth_service, "load_sai_config", growth_service.growth_enabled_from_config, True),
        (growth_service, "load_sai_config", growth_service.conversation_growth_enabled_from_config, False),
        (paths, "load_sai_config", librarian.answer_then_relate_from_config, True),
        (paths, "load_yaml", read_now.read_now_config, {}),
        (world_router, "load_sai_config", world_router.world_enabled_from_config, False),
        (world_router, "load_sai_config", world_router.require_verbatim_user_statement_from_config, False),
    ]


@pytest.mark.parametrize("index", range(7))
def test_an_unreadable_config_is_logged_and_keeps_the_default(index, monkeypatch, caplog):
    target, name, reader, default = _config_readers()[index]

    def broken(*_a):
        raise yaml.YAMLError("bad indent")

    monkeypatch.setattr(target, name, broken)
    with caplog.at_level(logging.WARNING):
        assert reader() == default
    assert _logged(caplog, "config/sai.yaml", "YAMLError"), caplog.text


@pytest.mark.parametrize("value", [True, 5, [1, 2]])
def test_a_read_now_value_that_is_not_a_mapping_keeps_the_defaults(value, monkeypatch, caplog):
    from sai import paths
    from sai.runtime import read_now

    monkeypatch.setattr(paths, "load_yaml", lambda *_a: {"read_now": value})
    with caplog.at_level(logging.WARNING, logger="sai.runtime.read_now"):
        assert read_now.read_now_config() == {}
    assert _logged(caplog, "read_now", type(value).__name__), caplog.text
    assert not _logged(caplog, str(value)), caplog.text


@pytest.mark.parametrize("index", range(7))
def test_a_bug_while_reading_config_is_raised(index, monkeypatch):
    target, name, reader, _default = _config_readers()[index]

    def bug(*_a):
        raise RuntimeError("bug")

    monkeypatch.setattr(target, name, bug)
    with pytest.raises(RuntimeError):
        reader()


def test_a_corrupt_cache_file_reads_as_a_miss_and_is_logged(tmp_path, caplog):
    from sai.connectors.cache import _read_json

    path = tmp_path / "entry.json"
    path.write_bytes(b"{\xff")
    with caplog.at_level(logging.WARNING, logger="sai.connectors.cache"):
        assert _read_json(path) is None
    assert _logged(caplog, "entry.json", "UnicodeDecodeError"), caplog.text
    path.write_text("[" * 100_000, encoding="utf-8")
    assert _read_json(path) is None


def test_a_failing_attempt_listener_is_logged_and_the_call_still_answers(caplog):
    from sai.models.routing import ModelRouter
    from sai.models.schema import ModelRequest

    router = ModelRouter(config={
        "providers": {"mock": {"enabled": True}},
        "routing_rules": {"default": ["mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock"]}},
        "latency_preference": {"medium": {"prefer": ["mock"]}},
    })

    def listener(_info):
        raise KeyError("x")

    with caplog.at_level(logging.WARNING, logger="sai.models.routing"):
        result = router.generate_request(ModelRequest(prompt="hi"), provider="mock", on_attempt=listener)
    assert result.text
    assert _logged(caplog, "attempt listener", "KeyError"), caplog.text


def test_a_local_provider_check_that_raises_is_logged_and_skipped(caplog):
    from sai.models.model_sweep import LOCAL, ModelSweep

    class Local:
        def available(self):
            raise OSError("probe")

    router = SimpleNamespace(
        providers={LOCAL: Local()}, _owner_sorted=lambda names: names, route_disabled=lambda _n: False,
        health=SimpleNamespace(ever_succeeded=lambda _n: False))
    with caplog.at_level(logging.WARNING, logger="sai.models.model_sweep"):
        assert ModelSweep(router, lambda *_a: []).plan() == {}
    assert _logged(caplog, LOCAL, "OSError"), caplog.text


def test_a_failed_name_verdict_is_logged(caplog):
    from sai.runtime.reflex import ReflexShadow

    class Down:
        name = "down"

        def ask(self, *_a):
            raise TimeoutError("slow")

    shadow = ReflexShadow(settings=SimpleNamespace(get_reflex=lambda: {"domain_names": True}),
                          provider=Down(), configured=lambda: True)
    with caplog.at_level(logging.WARNING, logger="sai.runtime.reflex"):
        assert shadow.name_verdict(["Nutrition"], "food") is None
    assert _logged(caplog, "TimeoutError"), caplog.text


def test_a_failing_stream_listener_is_logged_and_the_rest_still_hear(caplog):
    from sai.runtime.stream import RuntimeEventPublisher

    heard = []
    publisher = RuntimeEventPublisher(persist=False)
    publisher.subscribe(lambda _e: (_ for _ in ()).throw(ValueError("bad listener")))
    publisher.subscribe(heard.append)
    with caplog.at_level(logging.WARNING, logger="sai.runtime.stream"):
        event = publisher.emit(run_id="run_000000000542", event_type="core.request.received")
    assert heard == [event]
    assert _logged(caplog, "ValueError"), caplog.text


def test_a_claim_guard_helper_that_raises_is_logged(monkeypatch, caplog):
    from sai.runtime import support

    monkeypatch.setattr(support, "_negated", lambda _t: 1 / 0)
    with caplog.at_level(logging.WARNING, logger="sai.runtime.support"):
        assert support.claim_guard("10 mg")["ok"] is False
    assert _logged(caplog, "ZeroDivisionError"), caplog.text


# Personal context and knowledge bundles hide a failed load behind an in-memory index;
# test_living_004c_search 9d and 9e drive them from a locked file instead.
@pytest.mark.parametrize("store", ["memory", "knowledge candidates"])
def test_a_private_store_that_cannot_be_read_is_logged_and_gives_no_terms(caplog, store):
    from sai.runtime.research_service import ResearchService

    def broken(*_a, **_k):
        raise PermissionError(13, "Permission denied secret-body")

    def ok(*_a, **_k):
        return []

    core = SimpleNamespace(
        workspace_id="workspace.local-default",
        personal_context=SimpleNamespace(list_active=ok),
        memory=SimpleNamespace(list_recent=broken if store == "memory" else ok),
        knowledge=SimpleNamespace(list_bundles=ok),
        growth=SimpleNamespace(candidates=SimpleNamespace(list=broken if store == "knowledge candidates" else ok),
                               ref="u"),
        library=None,
        research=SimpleNamespace(store=SimpleNamespace(list=lambda **_k: [])),
    )
    with caplog.at_level(logging.WARNING, logger="sai.runtime.research_service"):
        assert ResearchService(core)._private_search_texts(SimpleNamespace(metadata={}), []) is None
    assert _logged(caplog, store, "PermissionError"), caplog.text
    assert "secret-body" not in caplog.text


def test_missing_private_store_files_are_no_data_not_a_refusal(tmp_path):
    from sai.runtime.research_service import ResearchService

    core = SimpleNamespace(
        workspace_id="workspace.local-default",
        personal_context=SimpleNamespace(list_active=lambda **_k: []),
        memory=SimpleNamespace(list_recent=lambda *_a, **_k: [SimpleNamespace(title="kept", content="memo")]),
        knowledge=SimpleNamespace(list_bundles=lambda **_k: []),
        growth=None,
        library=SimpleNamespace(file=str(tmp_path / "absent" / "library.jsonl"), workspace_id="workspace.local-default"),
        research=SimpleNamespace(store=SimpleNamespace(list=lambda **_k: [])),
    )
    assert ResearchService(core)._private_search_texts(SimpleNamespace(metadata={}), []) == ["kept memo"]


def test_the_system_view_logs_candidates_it_could_not_count(caplog):
    from sai.runtime import server

    def broken(*_a, **_k):
        raise OSError("disk")

    core = SimpleNamespace(safe_status=lambda: {},
                           growth=SimpleNamespace(list_candidates=broken, recent_events=broken, enabled=True))
    with caplog.at_level(logging.WARNING, logger="sai.runtime.server"):
        view = server._system_view(core)
    assert view["stores"][-1] == {"id": "candidates", "state": "OK", "count": 0}
    assert _logged(caplog, "candidates", "OSError"), caplog.text


def test_a_handler_with_no_headers_fails_closed():
    from sai.runtime.server import SaiRuntimeHandler

    handler = object.__new__(SaiRuntimeHandler)
    assert handler._client_wants_close() is False
    assert handler._body_boundary_safe() is False


def test_drain_and_linger_on_a_failing_socket_continue_and_leave_a_debug_record(caplog):
    from sai.runtime.server import SaiRuntimeHandler

    class Broken:
        def gettimeout(self):
            return None

        def settimeout(self, _value):
            raise OSError("closed")

    handler = object.__new__(SaiRuntimeHandler)
    handler.connection = Broken()
    with caplog.at_level(logging.DEBUG, logger="sai.runtime.server"):
        handler._drain_unread_body()
        assert handler._linger_close() == 0
    debug = [r.getMessage() for r in caplog.records if r.levelno == logging.DEBUG]
    for step in ("drain", "restore", "linger"):
        assert any(step in m and "OSError" in m for m in debug), debug


def test_drain_and_linger_on_a_closed_socket_return_quietly():
    from sai.runtime.server import SaiRuntimeHandler

    a, b = socket.socketpair()
    b.close()
    handler = object.__new__(SaiRuntimeHandler)
    handler.connection = a
    handler.rfile = a.makefile("rb")
    a.close()
    handler._drain_unread_body()
    assert handler._linger_close() == 0


def test_routing_response_garbage_and_deep_nesting_read_as_empty():
    from sai.runtime.world_router import parse_routing_response

    assert parse_routing_response("no json here") == {}
    assert parse_routing_response("{" + "[" * 100_000 + "}") == {}
    assert parse_routing_response('{"x": 1}') == {"x": 1}


def test_git_lookups_outside_a_repo_or_without_git_give_nothing(tmp_path, monkeypatch):
    from sai.runtime import core
    from sai.universes.coding import _git_info

    assert _git_info(str(tmp_path)) == {"repo": None, "branch": None}

    def no_git(*_a, **_k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert core._detect_git_commit() is None


def test_an_unreadable_spec_version_is_logged(tmp_path, monkeypatch, caplog):
    from sai.runtime import core

    spec = tmp_path / "docs" / "source" / "SPEC.yaml"
    spec.parent.mkdir(parents=True)
    spec.write_text("system: [unclosed\n", encoding="utf-8")
    monkeypatch.setattr("sai.paths.get_sai_root", lambda: tmp_path)
    with caplog.at_level(logging.WARNING, logger="sai.runtime.core"):
        assert core._detect_spec_version() is None
    assert _logged(caplog, "SPEC.yaml", "ParserError"), caplog.text


def test_provider_probes_that_cannot_run_report_unavailable(monkeypatch):
    from sai.models.providers import codex_cli
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    def no_powershell(*_a, **_k):
        raise FileNotFoundError("powershell")

    # os.name is shared by the whole process, so a Path built later on Linux would be a WindowsPath
    with monkeypatch.context() as m:
        m.setattr(codex_cli.os, "name", "nt")
        m.setattr(codex_cli.subprocess, "run", no_powershell)
        codex_cli._desktop_app_codex.cache_clear()  # lru_cache: neither read an earlier test's answer nor leave this one
        assert codex_cli._desktop_app_codex() is None
        codex_cli._desktop_app_codex.cache_clear()
    for key in ("k", "kéy"):
        p = OpenAICompatibleProvider("t", "http://127.0.0.1:1/v1", "m", api_key=key)
        assert p.available() is False


def test_a_missing_transcript_tool_reads_as_unavailable(monkeypatch):
    from sai.connectors.youtube.transcript import YtDlpTranscriptProvider

    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    assert YtDlpTranscriptProvider.available() is False


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows only")
def test_a_job_object_that_cannot_be_made_is_logged(monkeypatch, caplog):
    import pywintypes
    import win32job

    from sai.attachments import extract

    def refuse(*_a):
        raise pywintypes.error(5, "CreateJobObject", "Access is denied.")

    monkeypatch.setattr(win32job, "CreateJobObject", refuse)
    with caplog.at_level(logging.WARNING, logger="sai.attachments.extract"):
        assert extract._windows_job(0, 1 << 20) is None
    assert _logged(caplog, "error"), caplog.text
