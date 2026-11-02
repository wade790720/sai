"""TEST-ISOLATION-001 — automated tests cannot touch the person's real data.

Every test here runs inside the suite sandbox (tests/conftest.py,
tests/sandbox.py). Cases that MUST be refused use SANDBOX.expect(), which
asserts the refusal and does not count it against the test.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from sai.paths import get_data_dir, get_sai_root
from tests.sandbox import REPO, SANDBOX, SandboxViolation, canonical, inside, make_test_root, read_real

REAL_DATA = REPO / "data"
_ROOTS: dict[str, Path] = {}


def in_sandbox(path: Path) -> bool:
    return inside(canonical(path), canonical(get_sai_root()))


# -- 1-5: default stores of a fully persisting core land in the sandbox --------------------


def test_1_2_3_4_5_every_default_store_writes_into_the_test_root() -> None:
    """A core with EVERY persistence flag on and no store overridden: a chat
    turn, a Knowledge ingest + activation and an upload all write — and the
    files appear under this test's sandbox root (the guard, enforcing, would
    have failed the test on any write into real data)."""
    from sai.attachments import AttachmentService
    from sai.knowledge.ingestion import IngestionRequest, run_ingestion
    from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import promote_bundle
    from sai.runtime.core import SaiCore
    from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
    from sai.runtime.schema import SaiRequest

    data = get_data_dir()
    assert in_sandbox(data) and not any(inside(canonical(data), p) for p in SANDBOX.protected)
    core = SaiCore(prefer_mock=True, persist_events=True, persist_memory=True, persist_outcomes=True,
                   persist_reviews=True, persist_proposals=True, persist_conversations=True,
                   persist_personal_context=True, persist_knowledge=True, persist_world=True,
                   persist_cognition_jobs=True, persist_read_now=True, persist_attachments=True)
    core.chat(SaiRequest(input="hello"))  # conversations, events, cognition job, growth
    doc = get_sai_root() / "note.md"
    doc.write_text("# Note\n\nA sandboxed sentence about calm review.\n", encoding="utf-8")
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    run_ingestion(IngestionRequest(source_path=str(doc), run_id="iso-run", requested_destination_scope=scope))
    promote_bundle("iso-run", destination_scope=scope)  # the default workspace root, i.e. the sandbox
    AttachmentService(persist=True).upload(lambda sink: sink(b"plain text") or 10, declared_length=10,
                                           filename="a.txt", workspace_id="w")
    written = {p.relative_to(data).parts[0] for p in data.rglob("*") if p.is_file()}
    for area in ("conversations", "events", "knowledge", "attachments"):
        assert area in written, (area, sorted(written))
    assert inside(canonical(core.knowledge.root), canonical(data))


def test_1_shared_serve_is_isolated_and_asserts_it(tmp_path: Path) -> None:
    from tests.test_audit_corr_001 import _serve

    httpd, core, _ = _serve(tmp_path)
    try:
        assert inside(canonical(core.knowledge.root), canonical(tmp_path))
        assert inside(canonical(core.attachments.store.root), canonical(tmp_path))
    finally:
        httpd.shutdown()


# -- 6-10: misconfiguration is refused before the first write ------------------------------------


def test_6_17_a_store_pointed_at_the_real_workspace_fails_before_writing() -> None:
    from sai.runtime.conversation import ConversationStore

    with SANDBOX.expect("protected real data"):  # refused at construction: the store mkdirs its root
        ConversationStore(persist=True, persist_dir=REAL_DATA / "conversations").create_thread(
            workspace_id="w", title="must not land")
    with SANDBOX.expect("protected real data"):
        (REAL_DATA / "knowledge" / "workspace" / "workspace.local-default" / "x.yaml").write_text("x")


def test_7_env_override_to_the_real_root_is_refused(monkeypatch) -> None:
    from sai.runtime.conversation import ConversationStore

    monkeypatch.setenv("SAI_ROOT", str(REPO))  # someone points the suite at the real root
    with SANDBOX.expect("protected real data"):
        ConversationStore(persist=True).create_thread(workspace_id="w", title="x")
    with SANDBOX.expect("overlaps protected"):
        make_test_root(REAL_DATA / "not-a-test-root", SANDBOX.protected)


def test_8_link_escape_is_resolved_and_refused(tmp_path: Path) -> None:
    link = tmp_path / "innocent"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(REAL_DATA), str(link))  # a junction needs no privilege
        else:
            os.symlink(REAL_DATA, link)
    except OSError as exc:
        pytest.skip(f"cannot create a link here: {exc}")
    with SANDBOX.expect("protected real data"):
        (link / "escape.txt").write_text("x")
    os.rmdir(link) if sys.platform == "win32" else link.unlink()  # removes the link, not the target
    assert REAL_DATA.is_dir()


def test_9_sibling_prefix_is_not_containment(tmp_path: Path) -> None:
    root = canonical(tmp_path / "data")
    assert inside(canonical(tmp_path / "data" / "x"), root)
    for sibling in ("database", "data-old", "data2"):
        assert not inside(canonical(tmp_path / sibling / "x"), root), sibling
    (tmp_path / "database").mkdir()  # a sibling of a protected-like name is writable
    (tmp_path / "database" / "ok.txt").write_text("ok")


def test_10_relative_paths_are_resolved_before_the_check(monkeypatch) -> None:
    monkeypatch.chdir(REPO)
    with SANDBOX.expect("protected real data"):
        open("data/zz-relative.txt", "w")  # noqa: SIM115
    with SANDBOX.expect("protected real data"):
        Path("tests/../data/zz-relative.txt").write_bytes(b"x")
    assert not (REAL_DATA / "zz-relative.txt").exists()


def test_11_normal_temp_writes_work(tmp_path: Path) -> None:
    p = tmp_path / "a" / "b.txt"
    p.parent.mkdir(parents=True)
    p.write_text("fine")
    p.rename(tmp_path / "c.txt")
    (tmp_path / "c.txt").unlink()
    import sqlite3

    sqlite3.connect(str(tmp_path / "db.sqlite")).close()


# -- 12-14: each test has its own root; restart keeps only its own state ----------------------


@pytest.mark.serial  # module _ROOTS hand-off; must share one xdist worker
def test_12_14_first_test_writes_state() -> None:
    from sai.runtime.conversation import ConversationStore

    _ROOTS["first"] = get_sai_root()
    ConversationStore(persist=True).create_thread(workspace_id="w", title="only-in-first")


@pytest.mark.serial
def test_12_14_second_test_gets_a_fresh_root() -> None:
    from sai.runtime.conversation import ConversationStore

    if "first" not in _ROOTS:
        # The hand-off is a module global, so it needs its partner to have run first in this
        # process. Under xdist the pair can land on different workers; then there is nothing to compare.
        pytest.skip("partner test ran in another worker process")
    assert get_sai_root() != _ROOTS["first"]
    titles = [t.title for t in ConversationStore(persist=True).list_threads(workspace_id="w")]
    assert "only-in-first" not in titles


def test_13_restart_inside_one_test_keeps_that_tests_state() -> None:
    from sai.runtime.conversation import ConversationStore

    ConversationStore(persist=True).create_thread(workspace_id="w", title="survives-restart")
    again = ConversationStore(persist=True)  # a new process view of the same sandbox root
    assert "survives-restart" in [t.title for t in again.list_threads(workspace_id="w")]


# -- 15-16, 19: provider egress ----------------------------------------------------------------


def test_15_credentials_present_still_cause_no_egress(monkeypatch) -> None:
    import httpx

    from sai.models.routing import ModelRouter

    assert not os.environ.get("DASHSCOPE_API_KEY")  # stripped for every normal test
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-looks-real-but-is-not")
    router = ModelRouter()
    assert router.providers["qwen"].configured()
    with SANDBOX.expect("real network egress"):
        httpx.get("https://dashscope-intl.aliyuncs.com/compatible-mode/v1/models", timeout=5)
    with SANDBOX.expect("real network egress"):
        router.providers["qwen"].generate("hi", max_tokens=4)


def test_15_no_proxy_can_carry_egress_past_the_guard() -> None:
    # A loopback proxy (local Clash, company proxy, cloud agent proxy) is a loopback
    # connection the guard allows; the sandbox strips proxy settings so requests go direct.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        assert not os.environ.get(name), name


def test_15_loopback_stays_allowed() -> None:
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    cli = socket.create_connection(srv.getsockname(), timeout=2)
    cli.close()
    srv.close()


@pytest.mark.real_provider
def test_16_real_provider_tests_need_an_explicit_opt_in() -> None:
    # Reached only with SAI_TEST_REAL_PROVIDERS=1; a normal run reports it as skipped.
    assert os.environ.get("SAI_TEST_REAL_PROVIDERS") == "1"
    assert in_sandbox(get_data_dir())  # still inside the sandbox root


def test_19_003c_isolated_core_uses_only_fake_vision(tmp_path: Path) -> None:
    from tests.isolation import FakeVision, isolated_core

    core = isolated_core(tmp_path)
    routes = core.router.vision_routes()
    assert [r["provider"] for r in routes] == ["fakevis"]
    assert isinstance(core.router.providers["fakevis"], FakeVision)
    assert not core.router.providers["qwen"].configured()  # no real key in a normal test


# -- 18, 20: 003B stores and read-only access --------------------------------------------------


def test_18_attachment_and_snapshot_stores_are_sandboxed() -> None:
    from sai.attachments import AttachmentService

    svc = AttachmentService(persist=True)  # the production default location
    assert in_sandbox(svc.store.root)
    with SANDBOX.expect("protected real data"):
        AttachmentService(root=REAL_DATA / "attachments").store.open_temp()


def test_20_read_only_access_to_real_data_cannot_mutate() -> None:
    assert read_real(REPO / ".gitignore")  # reading is allowed
    with SANDBOX.expect("protected real data"):
        with open(REPO / ".env.local", "a"):
            pass
    with SANDBOX.expect("protected real data"):
        os.replace(REPO / "config" / "models.yaml", REPO / "config" / "models.yaml")
    with SANDBOX.expect("protected real data"):  # TEST-ISOLATION-003
        with open(REPO / "ui" / "src" / "generated" / "docs.bundle.json", "a"):
            pass


def test_violation_is_not_swallowable_by_except_exception() -> None:
    assert not issubclass(SandboxViolation, Exception)
    from sai.runtime.conversation import ConversationStore

    with SANDBOX.expect("protected real data"):
        try:
            ConversationStore(persist=True, persist_dir=REAL_DATA / "conversations").create_thread(
                workspace_id="w", title="x")
        except Exception:  # noqa: BLE001 — what a store's error handling would do
            pytest.fail("the refusal must not be an ordinary Exception")


def test_a_tests_own_monkeypatch_undo_cannot_unsandbox_it(monkeypatch) -> None:
    """Found during this ticket: 003B/003C helpers call monkeypatch.undo(),
    which used to revert the sandbox's SAI_ROOT to the real root mid-test."""
    monkeypatch.setenv("SOME_TEST_VAR", "1")
    monkeypatch.undo()
    assert in_sandbox(get_data_dir()) and os.environ.get("SAI_TEST_SANDBOX") == "1"
