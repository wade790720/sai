"""TEST-ISOLATION-001: automated tests cannot touch the person's real data.

Every test here runs inside the suite sandbox (tests/conftest.py,
tests/sandbox.py). Cases that MUST be refused use SANDBOX.expect(), which
asserts the refusal and does not count it against the test.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from sai.paths import get_data_dir, get_sai_root
from tests.sandbox import REPO, SANDBOX, SandboxViolation, canonical, inside, make_test_root, read_real

REAL_DATA = REPO / "data"
_ROOTS: dict[str, Path] = {}


def in_sandbox(path: Path) -> bool:
    return inside(canonical(path), canonical(get_sai_root()))


def test_1_2_3_4_5_every_default_store_writes_into_the_test_root() -> None:
    """A core with EVERY persistence flag on and no store overridden: a chat
    turn, a Knowledge ingest + activation and an upload all write, and the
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
    core.chat(SaiRequest(input="hello"))
    doc = get_sai_root() / "note.md"
    doc.write_text("# Note\n\nA sandboxed sentence about calm review.\n", encoding="utf-8")
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    run_ingestion(IngestionRequest(source_path=str(doc), run_id="iso-run", requested_destination_scope=scope))
    promote_bundle("iso-run", destination_scope=scope)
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


def test_6_17_a_store_pointed_at_the_real_workspace_fails_before_writing() -> None:
    from sai.runtime.conversation import ConversationStore

    with SANDBOX.expect("protected real data"):
        ConversationStore(persist=True, persist_dir=REAL_DATA / "conversations").create_thread(
            workspace_id="w", title="must not land")
    with SANDBOX.expect("protected real data"):
        (REAL_DATA / "knowledge" / "workspace" / "workspace.local-default" / "x.yaml").write_text("x")


def test_7_env_override_to_the_real_root_is_refused(monkeypatch) -> None:
    from sai.runtime.conversation import ConversationStore

    monkeypatch.setenv("SAI_ROOT", str(REPO))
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
    (tmp_path / "database").mkdir()
    (tmp_path / "database" / "ok.txt").write_text("ok")


def test_10_relative_paths_are_resolved_before_the_check(monkeypatch) -> None:
    monkeypatch.chdir(REPO)
    with SANDBOX.expect("protected real data"):
        open("data/zz-relative.txt", "w")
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


@pytest.mark.serial
def test_12_14_first_test_writes_state() -> None:
    from sai.runtime.conversation import ConversationStore

    _ROOTS["first"] = get_sai_root()
    ConversationStore(persist=True).create_thread(workspace_id="w", title="only-in-first")


@pytest.mark.serial
def test_12_14_second_test_gets_a_fresh_root() -> None:
    from sai.runtime.conversation import ConversationStore

    if "first" not in _ROOTS:
        pytest.skip("partner test ran in another worker process")
    assert get_sai_root() != _ROOTS["first"]
    titles = [t.title for t in ConversationStore(persist=True).list_threads(workspace_id="w")]
    assert "only-in-first" not in titles


def test_13_restart_inside_one_test_keeps_that_tests_state() -> None:
    from sai.runtime.conversation import ConversationStore

    ConversationStore(persist=True).create_thread(workspace_id="w", title="survives-restart")
    again = ConversationStore(persist=True)
    assert "survives-restart" in [t.title for t in again.list_threads(workspace_id="w")]


def test_15_credentials_present_still_cause_no_egress(monkeypatch) -> None:
    import httpx

    from sai.models.routing import ModelRouter

    assert not os.environ.get("DASHSCOPE_API_KEY")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-looks-real-but-is-not")
    router = ModelRouter()
    assert router.providers["qwen"].configured()
    with SANDBOX.expect("real network egress"):
        httpx.get("https://dashscope-intl.aliyuncs.com/compatible-mode/v1/models", timeout=5)
    with SANDBOX.expect("real network egress"):
        router.providers["qwen"].generate("hi", max_tokens=4)


def test_15_no_proxy_can_carry_egress_past_the_guard() -> None:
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
    assert os.environ.get("SAI_TEST_REAL_PROVIDERS") == "1"
    assert in_sandbox(get_data_dir())


def test_19_003c_isolated_core_uses_only_fake_vision(tmp_path: Path) -> None:
    from tests.isolation import FakeVision, isolated_core

    core = isolated_core(tmp_path)
    routes = core.router.vision_routes()
    assert [r["provider"] for r in routes] == ["fakevis"]
    assert isinstance(core.router.providers["fakevis"], FakeVision)
    assert not core.router.providers["qwen"].configured()


def test_18_attachment_and_snapshot_stores_are_sandboxed() -> None:
    from sai.attachments import AttachmentService

    svc = AttachmentService(persist=True)
    assert in_sandbox(svc.store.root)
    with SANDBOX.expect("protected real data"):
        AttachmentService(root=REAL_DATA / "attachments").store.open_temp()


def test_20_read_only_access_to_real_data_cannot_mutate() -> None:
    assert read_real(REPO / ".gitignore")
    with SANDBOX.expect("protected real data"):
        with open(REPO / ".env.local", "a"):
            pass
    with SANDBOX.expect("protected real data"):
        os.replace(REPO / "config" / "models.yaml", REPO / "config" / "models.yaml")
    with SANDBOX.expect("protected real data"):
        with open(REPO / "ui" / "src" / "generated" / "docs.bundle.json", "a"):
            pass


def test_violation_is_not_swallowable_by_except_exception() -> None:
    assert not issubclass(SandboxViolation, Exception)
    from sai.runtime.conversation import ConversationStore

    with SANDBOX.expect("protected real data"):
        try:
            ConversationStore(persist=True, persist_dir=REAL_DATA / "conversations").create_thread(
                workspace_id="w", title="x")
        except Exception:
            pytest.fail("the refusal must not be an ordinary Exception")


_CHILD_WRITE = """
import os, sys
from pathlib import Path
import sai
expect = Path(os.environ["SAI_EXPECT_PACKAGE"]).resolve()
got = Path(sai.__file__).resolve().parents[1]
if got != expect:
    print(f"package {got} != {expect}", file=sys.stderr)
    sys.exit(2)
from sai.changes import SOURCE_IMPORTED, record_change
from sai.paths import get_data_dir
root = get_data_dir()
marker = root / "changes" / "zz-guard-probe.jsonl"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("probe\\n", encoding="utf-8")
record_change(
    SOURCE_IMPORTED, subject_kind="source", subject_id="source.must-not", summary="Imported: must-not-land",
)
print(root)
"""

_CHILD_RESTORE = """
import sys
from pathlib import Path
root = Path(sys.argv[1])
backup = Path(sys.argv[2])
keep = set()
manifest = backup / "_manifest.txt"
if manifest.is_file():
    keep = {line for line in manifest.read_text(encoding="utf-8").splitlines() if line}
if root.is_dir():
    for path in root.rglob("*"):
        if path.is_file() and path.relative_to(root).as_posix() not in keep:
            path.unlink()
for rel in keep:
    src = backup / rel
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(src.read_bytes())
"""


def _data_snapshot(root: Path) -> dict[str, bytes]:
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _child_env(**extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SAI_TEST_SANDBOX", "PYTEST_CURRENT_TEST", "SAI_REQUIRE_ISOLATED_ROOT", "SAI_ROOT")
    }
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH")) if p)
    env["SAI_EXPECT_PACKAGE"] = str(REPO)
    env.update(extra)
    return env


def _run_child(tmp_path: Path, code: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=_child_env(**extra),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _restore_data(root: Path, before: dict[str, bytes], tmp_path: Path) -> None:
    """The suite sandbox refuses this process the unlink. A child with the flags off puts the tree back."""
    backup = tmp_path / "data-backup"
    backup.mkdir(exist_ok=True)
    for rel, blob in before.items():
        dest = backup / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
    (backup / "_manifest.txt").write_text("\n".join(sorted(before)), encoding="utf-8")
    subprocess.run(
        [sys.executable, "-c", _CHILD_RESTORE, str(root), str(backup)],
        cwd=tmp_path,
        env=_child_env(),
        check=True,
        timeout=60,
    )


def test_21_a_test_process_cannot_write_the_checkout_data(tmp_path: Path) -> None:
    """pytest does not load tests/conftest.py for a file outside tests/, so the
    monkeypatch never installs and record_change follows get_data_dir() into
    the checkout data/. A sandbox or pytest process has to fail before that write."""
    before = _data_snapshot(REAL_DATA)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    sibling = REPO / "data-old"
    try:
        allowed = _run_child(tmp_path, _CHILD_WRITE, SAI_TEST_SANDBOX="1", SAI_ROOT=str(scratch))
        assert allowed.returncode == 0, allowed.stderr
        assert (scratch / "data" / "changes" / "zz-guard-probe.jsonl").is_file()
        assert _data_snapshot(REAL_DATA) == before

        blocked = _run_child(tmp_path, _CHILD_WRITE, SAI_TEST_SANDBOX="1", SAI_ROOT=str(REPO))
        assert blocked.returncode != 0, blocked.stdout
        assert "real Sai data" in blocked.stderr

        bare = _run_child(
            tmp_path,
            _CHILD_WRITE,
            PYTEST_CURRENT_TEST="reviews/probe_620b_r1.py::test_other_entry_points_warm (call)",
        )
        assert bare.returncode != 0, bare.stdout
        assert "real Sai data" in bare.stderr
        assert _data_snapshot(REAL_DATA) == before

        sibling.mkdir(exist_ok=True)
        sibling_write = _run_child(
            tmp_path,
            "import os\nimport sai.paths\nfrom pathlib import Path\np = Path(os.environ['SAI_WRITE_TARGET'])\np.write_text('ok', encoding='utf-8')\n",
            SAI_TEST_SANDBOX="1",
            SAI_WRITE_TARGET=str(sibling / "ok.txt"),
        )
        assert sibling_write.returncode == 0, sibling_write.stderr
        assert (sibling / "ok.txt").read_text(encoding="utf-8") == "ok"
    finally:
        _restore_data(REAL_DATA, before, tmp_path)
        if (sibling / "ok.txt").is_file():
            (sibling / "ok.txt").unlink()
        if sibling.is_dir():
            sibling.rmdir()


def test_a_tests_own_monkeypatch_undo_cannot_unsandbox_it(monkeypatch) -> None:
    """Found during this ticket: 003B/003C helpers call monkeypatch.undo(),
    which used to revert the sandbox's SAI_ROOT to the real root mid-test."""
    monkeypatch.setenv("SOME_TEST_VAR", "1")
    monkeypatch.undo()
    assert in_sandbox(get_data_dir()) and os.environ.get("SAI_TEST_SANDBOX") == "1"
