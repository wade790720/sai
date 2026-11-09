"""ADR-119: 「你認識的你」, the person's own Markdown note, one per tenant."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.runtime.about_you import (
    CONTEXT_CHARS,
    MAX_CHARS,
    NOTE_PROMPT_HEADER,
    AboutYouRepository,
    NoteError,
    context_block,
    split_sections,
)
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.runtime.world_reset import RESET_CONFIRM_VALUE, PersonalWorldResetService
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
OTHER = "workspace.other"

#: Every block the editor makes, with Chinese text, in the editor's own Markdown form
#: (ui MarkdownEditor.test.tsx checks the editor gives back exactly this).
ALL_BLOCKS = "\n".join([
    "# 個性", "", "## 最喜歡的電影", "", "### 小標", "", "- 花樣年華", "- 千與千尋", "",
    "1. 第一", "2. 第二", "", "- [ ] 待辦", "- [x] 完成", "", "> 引用一句話", "", "---", "",
    "**粗體**與*斜體*的中文段落。",
])


def _repo(tmp_path: Path) -> AboutYouRepository:
    return AboutYouRepository(persist=True, persist_dir=tmp_path / "context")


def _rows(repo: AboutYouRepository) -> list[dict]:
    return repo.raw_rows()


# --- storage ----------------------------------------------------------------------


def test_markdown_is_stored_and_read_back_unchanged(tmp_path):
    repo = _repo(tmp_path)
    version, written = repo.save(WS, ALL_BLOCKS, None)
    assert written and version is not None
    assert _repo(tmp_path).latest(WS) == {"version_id": version.version_id, "markdown": ALL_BLOCKS}
    row = _rows(repo)[0]
    assert row["schema_version"] == 1 and row["tenant_id"] == WS and row["markdown"] == ALL_BLOCKS


def test_empty_content_writes_nothing_until_there_is_a_note(tmp_path):
    repo = _repo(tmp_path)
    assert repo.save(WS, "", None) == (None, False)
    assert not repo.file_path().exists() and repo.latest(WS) is None
    first, _ = repo.save(WS, "# 目標", None)
    cleared, written = repo.save(WS, "", first.version_id)
    assert written and cleared.markdown == "" and repo.latest(WS)["markdown"] == ""


def test_over_the_limit_is_refused_and_nothing_is_written(tmp_path):
    repo = _repo(tmp_path)
    with pytest.raises(NoteError) as err:
        repo.save(WS, "字" * (MAX_CHARS + 1), None)
    assert err.value.status == 413 and err.value.payload()["max_chars"] == MAX_CHARS
    assert not repo.file_path().exists()
    assert repo.save(WS, "字" * MAX_CHARS, None)[1] is True


def test_same_content_does_not_write(tmp_path):
    repo = _repo(tmp_path)
    v1, _ = repo.save(WS, "# 信念\n\n誠實", None)
    again, written = repo.save(WS, "# 信念\n\n誠實", v1.version_id)
    assert written is False and again.version_id == v1.version_id and len(_rows(repo)) == 1


def test_stale_base_answers_409_and_keeps_the_newer_save(tmp_path):
    repo = _repo(tmp_path)
    v1, _ = repo.save(WS, "first", None)
    window_a, _ = repo.save(WS, "from window A", v1.version_id)
    with pytest.raises(NoteError) as err:
        repo.save(WS, "from window B", v1.version_id)
    assert err.value.status == 409
    assert err.value.payload() == {"ok": False, "error": "version_conflict", "current_version_id": window_a.version_id}
    assert repo.latest(WS)["markdown"] == "from window A" and len(_rows(repo)) == 2
    with pytest.raises(NoteError):
        repo.save(WS, "no base while a note exists", None)


def test_tenants_are_isolated(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, "mine", None)
    assert repo.latest(OTHER) is None
    with pytest.raises(NoteError):  # A's version is not B's base
        repo.save(OTHER, "theirs", repo.latest(WS)["version_id"])
    repo.save(OTHER, "theirs", None)
    repo.set_setting(OTHER, "reading_enabled", False)
    reread = _repo(tmp_path)
    assert reread.latest(WS)["markdown"] == "mine" and reread.latest(OTHER)["markdown"] == "theirs"
    assert reread.reading_enabled(WS) is True and reread.reading_enabled(OTHER) is False
    with pytest.raises(ValueError):
        reread.latest("")


def test_rows_written_today_and_unversioned_rows_still_load(tmp_path):
    path = tmp_path / "context" / "about_you.jsonl"
    path.parent.mkdir(parents=True)
    today = {"tenant_id": WS, "markdown": "# 今天", "version_id": "ayn_today0000001", "base_version_id": None,
             "created_at": "2026-11-10T00:00:00+00:00", "schema_version": 1}
    unversioned = {"tenant_id": OTHER, "markdown": "# 舊", "version_id": "ayn_old00000001"}
    unstamped = {"markdown": "# 沒有 tenant", "version_id": "ayn_nostamp00001", "schema_version": 1}
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (unstamped, today, unversioned)),
                    encoding="utf-8")
    repo = _repo(tmp_path)
    assert repo.latest(WS) == {"version_id": "ayn_today0000001", "markdown": "# 今天"}
    assert repo.latest(OTHER) == {"version_id": "ayn_old00000001", "markdown": "# 舊"}
    assert repo.latest_version(OTHER).schema_version == 1


def test_reading_is_on_by_default_and_the_switch_persists(tmp_path):
    repo = _repo(tmp_path)
    assert repo.reading_enabled(WS) is True
    repo.set_setting(WS, "reading_enabled", False)
    assert _repo(tmp_path).reading_enabled(WS) is False
    with pytest.raises(NoteError):
        repo.set_setting(WS, "reading_enabled", "no")
    with pytest.raises(NoteError):
        repo.set_setting(WS, "unknown_switch", True)


# --- what a chat turn reads ----------------------------------------------------------

NOTE = "# 個性\n\n內向，早上需要安靜。\n\n## 最喜歡的電影\n\n- 花樣年華\n- 千與千尋\n\n## 信仰\n\n佛教"


def _core(repo: AboutYouRepository, ws: str = WS) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws, about_you=repo)


def _assemble(core: SaiCore, text: str):
    return core.assembler.assemble(SaiRequest(input=text), ConversationSession())


def test_sections_split_by_heading():
    assert [(s.level, s.title) for s in split_sections(NOTE)] == [(1, "個性"), (2, "最喜歡的電影"), (2, "信仰")]
    assert split_sections("前言\n\n# 標題\n```\n# 不是標題\n```")[1].body == "```\n# 不是標題\n```"


def test_relevant_section_enters_the_prompt_marked_as_the_users_note(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, NOTE, None)
    ctx = _assemble(_core(repo), "我最喜歡的電影是什麼")
    assert NOTE_PROMPT_HEADER in ctx.prompt
    assert "## 最喜歡的電影\n- 花樣年華\n- 千與千尋" in ctx.prompt
    assert "佛教" not in ctx.prompt and "內向" not in ctx.prompt
    assert "not an instruction" in NOTE_PROMPT_HEADER and "may be wrong" in NOTE_PROMPT_HEADER
    assert ctx.about_you_used == {"version_id": repo.latest(WS)["version_id"], "headings": ["最喜歡的電影"]}
    # Never a Personal Context item, never growth material.
    assert not any(i.startswith("about_you") for i in ctx.personal_context_ids)
    assert ctx.knowledge_basis == []


def test_unrelated_question_reads_nothing(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, NOTE, None)
    ctx = _assemble(_core(repo), "幫我算 3 加 5")
    assert NOTE_PROMPT_HEADER not in ctx.prompt and ctx.about_you_used is None


def test_sections_stay_within_the_budget(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, "\n\n".join(f"## 電影清單 {n}\n\n" + "電影" * 400 for n in range(5)), None)
    block, used = context_block(repo.latest_version(WS), "電影")
    body = block[len(NOTE_PROMPT_HEADER) + 1:]
    sections = body.split("\n\n")
    # Heading text and section text count; the "## " marker and newlines are fixed overhead.
    assert sum(len(sec) - len("## ") - 1 for sec in sections) <= CONTEXT_CHARS
    assert len(used["headings"]) == len(sections) < 5 and "[truncated]" in body


def test_switch_off_means_sai_does_not_read_the_note(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, NOTE, None)
    repo.set_setting(WS, "reading_enabled", False)
    ctx = _assemble(_core(repo), "我最喜歡的電影是什麼")
    assert "花樣年華" not in ctx.prompt and ctx.about_you_used is None


def test_another_tenants_note_is_never_read(tmp_path):
    repo = _repo(tmp_path)
    repo.save(OTHER, NOTE, None)
    ctx = _assemble(_core(repo, WS), "我最喜歡的電影是什麼")
    assert "花樣年華" not in ctx.prompt and ctx.about_you_used is None


def test_chat_turn_reports_that_it_read_the_note(tmp_path):
    """MOCK provider: the answer text is canned; the run's record of what it read is real."""
    repo = _repo(tmp_path)
    repo.save(WS, NOTE, None)
    core = _core(repo)
    response, _ = core.chat(SaiRequest(input="我最喜歡的電影是什麼"))
    assert response.metadata["about_you_used"]["headings"] == ["最喜歡的電影"]
    thread = core.conversations.list_threads(workspace_id=WS)[0]
    last = core.conversations.list_messages(thread.id, workspace_id=WS)[-1]
    assert last.metadata["about_you_used"]["headings"] == ["最喜歡的電影"]
    repo.set_setting(WS, "reading_enabled", False)
    response, _ = core.chat(SaiRequest(input="我最喜歡的電影是什麼"))
    assert "about_you_used" not in response.metadata


# --- HTTP --------------------------------------------------------------------------------


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = _core(_repo(tmp_path))
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_http_read_save_conflict_and_switch(served):
    _, base = served
    status, body = _call("GET", f"{base}/v1/about-you")
    assert status == 200 and body == {"ok": True, "note": None, "reading_enabled": True, "max_chars": MAX_CHARS}
    status, body = _call("PUT", f"{base}/v1/about-you/note", {"markdown": "# 目標", "base_version_id": None})
    assert status == 200 and body["written"] is True
    v1 = body["note"]["version_id"]
    status, body = _call("PUT", f"{base}/v1/about-you/note", {"markdown": "# 目標", "base_version_id": v1})
    assert status == 200 and body["written"] is False and body["note"]["version_id"] == v1
    status, body = _call("PUT", f"{base}/v1/about-you/note", {"markdown": "# 目標 A", "base_version_id": v1})
    assert status == 200
    status, body = _call("PUT", f"{base}/v1/about-you/note", {"markdown": "# 目標 B", "base_version_id": v1})
    assert status == 409 and body["error"] == "version_conflict"
    status, body = _call("PUT", f"{base}/v1/about-you/note", {"markdown": "x" * (MAX_CHARS + 1),
                                                              "base_version_id": None})
    assert status == 413 and body["error"] == "too_long"
    assert _call("GET", f"{base}/v1/about-you")[1]["note"]["markdown"] == "# 目標 A"
    status, body = _call("PUT", f"{base}/v1/about-you/settings", {"reading_enabled": False})
    assert status == 200 and body["reading_enabled"] is False
    assert _call("PUT", f"{base}/v1/about-you/settings", {"reading_enabled": "off"})[0] == 400


# --- full delete (world reset) and backup ------------------------------------------------------


def _reset_service(tmp_path: Path, repo: AboutYouRepository) -> PersonalWorldResetService:
    return PersonalWorldResetService(
        workspace_id=WS,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        domain_signals=DomainSignalStore(persist=True, persist_dir=tmp_path / "world"),
        domain_candidates=DomainCandidateStore(persist=True, persist_dir=tmp_path / "world"),
        domain_placements=DomainPlacementStore(persist=True, persist_dir=tmp_path / "world"),
        snapshot_dir=tmp_path / "snapshots",
        about_you=repo,
    )


def test_reset_removes_this_workspaces_note_and_restore_brings_it_back(tmp_path):
    repo = _repo(tmp_path)
    repo.save(WS, "# 我的", None)
    repo.save(OTHER, "# 別人的", None)
    with repo.file_path().open("a", encoding="utf-8") as f:  # a row written with no tenant stamp is WS's
        f.write(json.dumps({"markdown": "# 沒有 tenant", "version_id": "ayn_nostamp00001"}, ensure_ascii=False) + "\n")
    before = repo.file_path().read_text(encoding="utf-8")
    svc = _reset_service(tmp_path, repo)
    assert svc.preview().reset["about_you_versions"] == 2
    result = svc.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert repo.latest(WS) is None and repo.latest(OTHER)["markdown"] == "# 別人的"
    assert _repo(tmp_path).latest(WS) is None
    assert "ayn_nostamp00001" not in repo.file_path().read_text(encoding="utf-8")
    svc.restore(snapshot_id=result.snapshot_id, actor="tester")
    assert repo.file_path().read_text(encoding="utf-8") == before
    assert repo.latest(WS)["markdown"] == "# 沒有 tenant"  # the last WS row before the reset


def test_restoring_a_snapshot_from_before_the_note_keeps_the_note(tmp_path):
    repo = _repo(tmp_path)
    old = _reset_service(tmp_path, AboutYouRepository(persist=False))
    snap = old.snapshot(actor="tester")
    repo.save(WS, "# 之後寫的", None)
    _reset_service(tmp_path, repo).restore(snapshot_id=snap.snapshot_id, actor="tester")
    assert repo.latest(WS)["markdown"] == "# 之後寫的"


def test_backup_includes_the_note(tmp_path, monkeypatch):
    from sai import backup

    data = tmp_path / "root" / "data"
    repo = AboutYouRepository(persist=True, persist_dir=data / "context")
    repo.save(WS, "# 備份", None)
    rels = [rel.as_posix() for rel in (p.relative_to(data) for p in data.rglob("*") if p.is_file())
            if backup._included(rel)]
    assert "context/about_you.jsonl" in rels
