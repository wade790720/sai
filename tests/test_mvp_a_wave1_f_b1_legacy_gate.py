"""SAI-MVP-A-WAVE1-MERGE-CLOSEOUT-001 — F-B1 legacy gate.

Rows confirmed before F-B1 carry no confirmed_claim. Before F-B1 an edit copied
confirmed_by/confirmed_at onto the new row, so an inherited confirmation can
carry a confirmed_at in the same second as the row's created_at (or a later one
after a clock step back). Seconds cannot tell it apart from a real confirm().

Only update_supersede() ever wrote a confirmation onto a row it created, and that
row always has `supersedes`. So an old confirmation holds only on a row with no
`supersedes`; any other old INFERRED confirmation is unprovable and fails closed
until the person confirms it again. Rows are read, never rewritten."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore
from sai.vocabulary import CONFIRMED_STATUS
from tests.test_mvp_a_wave1_f_b1_revision_integrity import LIGHT, WS, _prompt, _req, _selected
from tests.test_mvp_a_wave1_read_now_intent import _serve

T0, T1 = "2026-10-01T00:00:00+00:00", "2026-10-02T00:00:00+00:00"
BASE = {"workspace_id": WS, "category": "PREFERENCE", "title": "dark themes", "origin": "INFERRED",
        "status": "active", "provenance": "future_inference_proposal", "lifecycle": CONFIRMED_STATUS}


def _row(item_id: str, content: str, created: str, confirmed: str, supersedes: str | None = None) -> dict:
    return {**BASE, "id": item_id, "content": content, "supersedes": supersedes, "created_at": created,
            "updated_at": max(created, confirmed), "metadata": {"confirmed_by": "user", "confirmed_at": confirmed}}


ROWS = [
    # a real confirm() in the same second the row was created: still trusted
    _row("ctx_direct_same_second", "likes dark themes in interfaces", T1, T1),
    # inherited by an edit in the same second as the confirmation
    _row("ctx_inherited_same_second", "likes bright light themes in interfaces", T1, T1, supersedes="ctx_old_a"),
    # inherited after a clock step back: confirmed_at looks later than created_at
    _row("ctx_inherited_clock_step", "likes light pastel themes in interfaces", T0, T1, supersedes="ctx_old_b"),
    # an edited row a person confirmed later: real, but not provable from the row alone
    _row("ctx_edit_then_confirmed", "likes light grey themes in interfaces", T0, T1, supersedes="ctx_old_c"),
]
UNPROVABLE = ("ctx_inherited_same_second", "ctx_inherited_clock_step", "ctx_edit_then_confirmed")


def _store(tmp_path: Path) -> tuple[PersonalContextStore, Path, str]:
    path = tmp_path / "items.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in ROWS), "utf-8")
    return PersonalContextStore(persist=True, persist_dir=tmp_path), path, path.read_text("utf-8")


def test_unprovable_old_confirmations_fail_closed(tmp_path: Path) -> None:
    pc, path, before = _store(tmp_path)
    assert "ctx_direct_same_second" in _selected(pc)
    for item_id in UNPROVABLE:
        assert item_id not in _selected(pc, LIGHT)
        assert pc.get(item_id).needs_reconfirmation
    assert not pc.get("ctx_direct_same_second").needs_reconfirmation
    prompt = _prompt(pc, LIGHT)
    assert "bright light" not in prompt and "pastel" not in prompt and "light grey" not in prompt
    assert path.read_text("utf-8") == before  # read-only


def test_reconfirmation_restores_and_is_append_only(tmp_path: Path) -> None:
    pc, path, before = _store(tmp_path)
    for item_id in UNPROVABLE:
        again = pc.confirm(item_id)
        assert again.metadata["confirmed_claim"] and not again.needs_reconfirmation
        assert item_id in _selected(pc, LIGHT)
    assert path.read_text("utf-8").startswith(before)
    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert all(i in _selected(reloaded, LIGHT) for i in UNPROVABLE)


def test_declared_and_g10_never_need_reconfirmation() -> None:
    pc = PersonalContextStore(persist=False)
    declared = pc.create(category="PREFERENCE", title="dark mode", content="dark mode interfaces please",
                         workspace_id=WS)
    legacy = pc.create(category="PREFERENCE", title="serif", content="serif fonts please", workspace_id=WS,
                       provenance="explicit_user_statement", lifecycle=CONFIRMED_STATUS)
    assert legacy.legacy_auto_admitted
    assert not declared.needs_reconfirmation and not legacy.needs_reconfirmation
    assert declared.to_safe_dict()["needs_reconfirmation"] is False


def test_http_world_flags_unprovable_rows_and_confirm_restores(monkeypatch, tmp_path: Path) -> None:
    pc, path, before = _store(tmp_path)
    other = pc.create(category="PREFERENCE", title="x", content="likes light grey themes", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id="workspace.other")
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, personal_context=pc)
    httpd, base = _serve(monkeypatch, core)

    def used(text: str = LIGHT) -> list[str]:
        assert _req("POST", f"{base}/v1/chat", {"input": text})[0] == 200
        return list(core.last_run.personal_context_used)

    try:
        with urllib.request.urlopen(f"{base}/v1/world", timeout=15) as resp:
            items = {i["id"]: i for i in json.loads(resp.read())["self_items"]}
        assert {k for k, v in items.items() if v["needs_reconfirmation"]} == set(UNPROVABLE)
        assert not any(i in used() for i in UNPROVABLE)
        assert _req("PATCH", f"{base}/v1/context/ctx_edit_then_confirmed", {"confirm": True})[0] == 200
        assert "ctx_edit_then_confirmed" in used()
        assert _req("PATCH", f"{base}/v1/context/{other.id}", {"confirm": True})[0] == 404
    finally:
        httpd.shutdown()
    assert path.read_text("utf-8").startswith(before)
