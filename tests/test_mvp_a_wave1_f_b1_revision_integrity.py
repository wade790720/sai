"""SAI-MVP-A-WAVE1-F-B1-CLOSURE-001: a person confirms one assertion, not an id
whose content can change. A confirmed INFERRED Self item whose claim is edited
goes back to CANDIDATE and must be confirmed again; a whitespace-only edit keeps
the confirmation. Superseded versions are never revived by an edit, and a
client cannot supply confirmation fields. DECLARED and legacy (G10) rows keep
their edit contract. No network: loopback HTTP only."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore, select_relevant_context
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS
from tests.test_mvp_a_wave1_read_now_intent import _serve

WS = "workspace.local-default"
ASK = "Recommend a UI theme for my interfaces"
LIGHT = "Recommend a light UI theme for my interfaces"


def _inferred(pc: PersonalContextStore, ws: str = WS, **kw):
    return pc.create(category="PREFERENCE", title="dark themes", content="likes dark themes in interfaces",
                     origin="INFERRED", provenance="future_inference_proposal", workspace_id=ws, **kw)


def _selected(pc: PersonalContextStore, text: str = ASK) -> list[str]:
    return [i.id for i in select_relevant_context(pc.list_active(workspace_id=WS), request_text=text)]


def _prompt(pc: PersonalContextStore, text: str = ASK) -> str:
    return ContextAssembler(personal_context=pc, workspace_id=WS).assemble(SaiRequest(input=text),
                                                                          ConversationSession()).prompt


def test_substantive_edit_needs_reconfirmation() -> None:
    pc = PersonalContextStore(persist=False)
    item = pc.confirm(_inferred(pc).id)
    assert _selected(pc) == [item.id]
    edited = pc.update_supersede(item.id, content="likes bright light themes in interfaces")
    assert edited.lifecycle == CANDIDATE_STATUS and edited.origin == "INFERRED"
    assert "confirmed_by" not in edited.metadata and "confirmed_at" not in edited.metadata
    assert _selected(pc, LIGHT) == [] and "light themes" not in _prompt(pc, LIGHT)
    assert pc.get(item.id).status == "archived"  # the confirmed old version is not revived either
    again = pc.confirm(edited.id)
    assert again.lifecycle == CONFIRMED_STATUS and again.metadata["confirmed_by"] == "user"
    assert _selected(pc, LIGHT) == [edited.id]
    line = next(x for x in _prompt(pc, LIGHT).splitlines() if "light themes" in x)
    assert "Sai inferred this; the person confirmed it" in line


def test_title_or_category_change_is_substantive() -> None:
    pc = PersonalContextStore(persist=False)
    a = pc.confirm(_inferred(pc).id)
    assert pc.update_supersede(a.id, title="light themes").lifecycle == CANDIDATE_STATUS
    b = pc.confirm(_inferred(pc).id)
    assert pc.update_supersede(b.id, category="VALUE").lifecycle == CANDIDATE_STATUS


def test_whitespace_or_metadata_only_edit_keeps_confirmation() -> None:
    pc = PersonalContextStore(persist=False)
    a = pc.confirm(_inferred(pc).id)
    spaced = pc.update_supersede(a.id, content="  likes   dark themes\nin interfaces ")
    assert spaced.lifecycle == CONFIRMED_STATUS and spaced.metadata["confirmed_by"] == "user"
    tagged = pc.update_supersede(spaced.id, metadata={"note": "x"})
    assert tagged.lifecycle == CONFIRMED_STATUS and _selected(pc) == [tagged.id]


def test_confirmation_records_the_confirmed_claim_and_selection_checks_it() -> None:
    pc = PersonalContextStore(persist=False)
    item = pc.confirm(_inferred(pc).id)
    assert item.metadata.get("confirmed_claim")
    # A CONFIRMED row whose content no longer matches the claim the person confirmed
    # (whatever wrote it) is not trusted.
    same_claim = _inferred(pc, lifecycle=CONFIRMED_STATUS,
                       metadata={"confirmed_by": "user", "confirmed_claim": item.metadata["confirmed_claim"]})
    stale = pc.create(category="PREFERENCE", title="dark themes", content="likes light themes in interfaces",
                      origin="INFERRED", provenance="future_inference_proposal", workspace_id=WS,
                      lifecycle=CONFIRMED_STATUS, metadata=dict(item.metadata))
    selected = _selected(pc)
    assert item.id in selected and same_claim.id in selected  # same claim: the confirmation is about this text
    assert stale.id not in _selected(pc, LIGHT)


def test_edit_then_restart_does_not_regain_confirmation(tmp_path: Path) -> None:
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = pc.confirm(_inferred(pc).id)
    edited = pc.update_supersede(item.id, content="likes bright light themes in interfaces")
    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert reloaded.get(edited.id).lifecycle == CANDIDATE_STATUS
    assert reloaded.get(item.id).status == "archived"
    assert _selected(reloaded, LIGHT) == [] and _selected(reloaded) == []


def test_superseded_or_rejected_version_cannot_be_edited_back() -> None:
    pc = PersonalContextStore(persist=False)
    item = pc.confirm(_inferred(pc).id)
    pc.update_supersede(item.id, content="likes bright light themes in interfaces")
    before = len(pc.list_active(workspace_id=WS))
    for kw in ({"content": "likes dark themes in interfaces"}, {"metadata": {"n": 1}}):
        try:
            pc.update_supersede(item.id, **kw)
            raise AssertionError("an archived version was edited")
        except KeyError:
            pass
    rejected = pc.reject(pc.confirm(_inferred(pc).id).id)
    try:
        pc.update_supersede(rejected.id, content="x")
        raise AssertionError("a rejected version was edited")
    except KeyError:
        pass
    assert len(pc.list_active(workspace_id=WS)) == before
    assert _selected(pc) == []


def test_declared_and_legacy_edits_keep_their_contract() -> None:
    pc = PersonalContextStore(persist=False)
    declared = pc.create(category="PREFERENCE", title="dark themes", content="likes dark themes in interfaces",
                         workspace_id=WS)
    edited = pc.update_supersede(declared.id, content="likes light themes in interfaces")
    assert edited.lifecycle == CONFIRMED_STATUS and _selected(pc, LIGHT) == [edited.id]
    legacy = pc.create(category="PREFERENCE", title="dark mode", content="dark mode interfaces please",
                       provenance="explicit_user_statement", workspace_id=WS, lifecycle=CONFIRMED_STATUS)
    assert legacy.legacy_auto_admitted
    edited_legacy = pc.update_supersede(legacy.id, content="light mode interfaces please")
    assert edited_legacy.lifecycle == CONFIRMED_STATUS and edited_legacy.legacy_auto_admitted
    assert edited_legacy.id in _selected(pc, LIGHT)


# ---- HTTP + SaiCore ---------------------------------------------------------------


def _req(method: str, url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method=method,
                                 headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_http_confirm_edit_reconfirm_and_spoofing(monkeypatch, tmp_path: Path) -> None:
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = _inferred(pc)
    other = _inferred(pc, ws="workspace.other")
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, personal_context=pc)
    httpd, base = _serve(monkeypatch, core)

    def used(text: str = ASK) -> list[str]:
        assert _req("POST", f"{base}/v1/chat", {"input": text})[0] == 200
        return list(core.last_run.personal_context_used)

    try:
        assert _req("PATCH", f"{base}/v1/context/{item.id}", {"confirm": True})[0] == 200
        assert used() == [item.id]
        s, body = _req("PATCH", f"{base}/v1/context/{item.id}", {"content": "likes bright light themes in interfaces"})
        new = body["item"]
        assert s == 200 and new["lifecycle"] == CANDIDATE_STATUS and "confirmed_by" not in new["metadata"]
        assert used(LIGHT) == [] and used() == []
        assert _req("PATCH", f"{base}/v1/context/{item.id}", {"content": "likes dark themes in interfaces"})[0] == 404
        assert _req("PATCH", f"{base}/v1/context/{new['id']}", {"confirm": True})[0] == 200
        assert used(LIGHT) == [new["id"]]
        # spoofing: client-supplied confirmation fields are dropped, never trusted
        s, body = _req("POST", f"{base}/v1/context", {
            "category": "PREFERENCE", "title": "serif fonts", "content": "likes serif fonts in interfaces",
            "origin": "INFERRED", "lifecycle": "CONFIRMED",
            "metadata": {"confirmed_by": "user", "confirmed_at": "2020", "confirmed_claim": "x", "note": "kept"}})
        assert s == 200 and body["item"]["lifecycle"] == CANDIDATE_STATUS
        assert body["item"]["metadata"] == {"note": "kept"}
        # foreign Workspace: edit and confirm are masked as missing
        assert _req("PATCH", f"{base}/v1/context/{other.id}", {"content": "x"})[0] == 404
        assert _req("PATCH", f"{base}/v1/context/{other.id}", {"confirm": True})[0] == 404
        assert pc.get(other.id).lifecycle == CANDIDATE_STATUS
    finally:
        httpd.shutdown()
    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert _selected(reloaded, LIGHT) == [new["id"]]
    assert reloaded.get(item.id).status == "archived"


def test_rows_from_before_f_b1_are_read_not_rewritten(tmp_path: Path) -> None:
    """Old rows carry no confirmed_claim. A confirmation an edit copied onto a newer
    row predates that row and is not trusted; a direct old confirmation still holds."""
    base = {"workspace_id": WS, "category": "PREFERENCE", "title": "dark themes", "origin": "INFERRED",
            "status": "active", "provenance": "future_inference_proposal", "lifecycle": CONFIRMED_STATUS}
    direct = {**base, "id": "ctx_direct", "content": "likes dark themes in interfaces",
              "created_at": "2026-10-01T00:00:00+00:00", "updated_at": "2026-10-02T00:00:00+00:00",
              "metadata": {"confirmed_by": "user", "confirmed_at": "2026-10-02T00:00:00+00:00"}}
    inherited = {**base, "id": "ctx_inherited", "content": "likes bright light themes in interfaces",
                 "supersedes": "ctx_old", "created_at": "2026-10-05T00:00:00+00:00",
                 "updated_at": "2026-10-05T00:00:00+00:00",
                 "metadata": {"confirmed_by": "user", "confirmed_at": "2026-10-02T00:00:00+00:00"}}
    no_by = {**base, "id": "ctx_no_by", "content": "likes serif fonts in interfaces",
             "created_at": "2026-10-01T00:00:00+00:00", "updated_at": "2026-10-01T00:00:00+00:00", "metadata": {}}
    path = tmp_path / "items.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in (direct, inherited, no_by)), "utf-8")
    before = path.read_text("utf-8")
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert _selected(pc) == ["ctx_direct"] and "ctx_inherited" not in _selected(pc, LIGHT)
    assert path.read_text("utf-8") == before  # read-only: nothing rewritten
    for item_id in ("ctx_inherited", "ctx_no_by"):  # a human can still confirm them
        assert pc.confirm(item_id).metadata["confirmed_claim"]
    assert "ctx_inherited" in _selected(pc, LIGHT)
    assert path.read_text("utf-8").startswith(before)  # append-only


def test_unicode_folding_is_not_format_only() -> None:
    """Verifier F-B1 note 1: NFKC would fold 10⁶ into 106. Only whitespace runs are format."""
    pc = PersonalContextStore(persist=False)
    item = pc.confirm(pc.create(category="CONSTRAINT", title="budget", content="budget under 10⁶ yen",
                                origin="INFERRED", provenance="future_inference_proposal", workspace_id=WS).id)
    assert pc.update_supersede(item.id, content="budget under 106 yen").lifecycle == CANDIDATE_STATUS
    other = pc.confirm(_inferred(pc).id)
    assert pc.update_supersede(other.id, content="likes dark themes in\tinterfaces").lifecycle == CONFIRMED_STATUS
