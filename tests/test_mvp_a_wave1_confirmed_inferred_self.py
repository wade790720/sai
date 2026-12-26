"""SAI-MVP-A-WAVE1 Task B (G1): a Self item Sai inferred and the person then
confirmed (「對，這是我」) shapes answers in its own Workspace. Unconfirmed,
rejected, unrecorded and foreign-Workspace items still never do."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextItem, PersonalContextStore, select_relevant_context
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, OBSERVED_STATUS
from tests.test_runtime_settings_002 import _post

WS = "workspace.local-default"
ASK = "Recommend a UI theme for my interfaces"


def _inferred(pc: PersonalContextStore, ws: str = WS, **kw):
    return pc.create(category="PREFERENCE", title="dark themes", content="likes dark themes in interfaces",
                     origin="INFERRED", provenance="future_inference_proposal", workspace_id=ws, **kw)


def _found(item: PersonalContextItem | None) -> PersonalContextItem:
    assert item is not None
    return item


def _context_used(core: SaiCore) -> list[str]:
    assert core.last_run is not None
    return list(core.last_run.personal_context_used)


def _ids(items) -> list[str]:
    return [i.id for i in items]


def test_confirmed_inferred_item_is_selected() -> None:
    pc = PersonalContextStore(persist=False)
    item = _inferred(pc)
    assert item.lifecycle == CANDIDATE_STATUS
    assert select_relevant_context([item], request_text=ASK) == []
    confirmed = _found(pc.confirm(item.id))
    assert confirmed.origin == "INFERRED" and confirmed.metadata["confirmed_by"] == "user"
    assert _ids(select_relevant_context([confirmed], request_text=ASK)) == [item.id]


def test_unconfirmed_lifecycles_stay_out() -> None:
    pc = PersonalContextStore(persist=False)
    observed = _inferred(pc, lifecycle=OBSERVED_STATUS)
    unrecorded = _inferred(pc, lifecycle=CONFIRMED_STATUS)
    assert "confirmed_by" not in unrecorded.metadata
    assert select_relevant_context([observed, unrecorded], request_text=ASK) == []


def test_rejected_or_archived_after_confirm_stays_out() -> None:
    pc = PersonalContextStore(persist=False)
    a, b = _inferred(pc), _inferred(pc)
    pc.confirm(a.id)
    pc.confirm(b.id)
    rejected = _found(pc.reject(a.id, reason="not me"))
    archived = _found(pc.deactivate(b.id))
    assert rejected.lifecycle == "REJECTED" and archived.status == "archived"
    assert select_relevant_context([rejected, archived], request_text=ASK) == []
    assert pc.list_active(workspace_id=WS) == []


def test_confirmation_survives_restart_and_history_is_kept(tmp_path: Path) -> None:
    item = _inferred(PersonalContextStore(persist=True, persist_dir=tmp_path))
    PersonalContextStore(persist=True, persist_dir=tmp_path).confirm(item.id)

    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    [active] = reloaded.list_active(workspace_id=WS)
    assert _ids(select_relevant_context([active], request_text=ASK)) == [item.id]
    rows = [json.loads(x) for x in (tmp_path / "items.jsonl").read_text("utf-8").splitlines() if x.strip()]
    assert [(r["lifecycle"], r["origin"], r["provenance"]) for r in rows] == [
        (CANDIDATE_STATUS, "INFERRED", "future_inference_proposal"),
        (CONFIRMED_STATUS, "INFERRED", "future_inference_proposal"),
    ]
    assert rows[1]["metadata"]["confirmed_by"] == "user" and rows[1]["metadata"]["confirmed_at"]


def test_prompt_marks_the_item_as_a_confirmed_inference() -> None:
    pc = PersonalContextStore(persist=False)
    pc.confirm(_inferred(pc).id)
    pc.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.", workspace_id=WS)
    assembled = ContextAssembler(personal_context=pc, workspace_id=WS).assemble(SaiRequest(input=ASK),
                                                                                 ConversationSession())
    header = _fence_header(assembled.prompt, "likes dark themes")
    assert header.startswith("[PREFERENCE]") and "Sai inferred" in header and "confirmed" in header
    lang = _fence_header(assembled.prompt, "Prefer Traditional Chinese")
    assert lang.startswith("[LANGUAGE]") and "Sai inferred" not in lang


def _fence_header(prompt: str, text: str) -> str:
    lines = prompt.splitlines()
    i = next(n for n, x in enumerate(lines) if text in x)
    assert lines[i - 1].startswith("<<<CONTEXT ") and lines[i - 1].endswith(" BEGIN>>>")
    return lines[i - 2]


def test_foreign_workspace_confirmed_inference_stays_out() -> None:
    pc = PersonalContextStore(persist=False)
    pc.confirm(_inferred(pc, ws="workspace.other").id)
    core = SaiCore(prefer_mock=True, workspace_id=WS, personal_context=pc)
    core.handle(SaiRequest(input=ASK))
    assert _context_used(core) == []


def _serve(monkeypatch, core):
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _patch(url: str, body: dict) -> int:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="PATCH",
                                 headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


def test_http_confirm_then_chat_uses_the_item_reject_removes_it(monkeypatch, tmp_path: Path) -> None:
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = _inferred(pc)
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, personal_context=pc)
    httpd, base = _serve(monkeypatch, core)
    try:
        _post(f"{base}/v1/chat", {"input": ASK})
        before = _context_used(core)
        assert _patch(f"{base}/v1/context/{item.id}", {"confirm": True}) == 200
        _post(f"{base}/v1/chat", {"input": ASK})
        after_confirm = _context_used(core)
        assert _patch(f"{base}/v1/context/{item.id}", {"reject": True}) == 200
        _post(f"{base}/v1/chat", {"input": ASK})
        after_reject = _context_used(core)
    finally:
        httpd.shutdown()
    assert before == [] and after_confirm == [item.id] and after_reject == []
