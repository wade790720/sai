"""Owner-approved Daily Sync editing: the person edits item text or adds an
item, and every item still points at one of their projects or highlights."""

from __future__ import annotations

from tests.test_daily_m4 import DAY, WS, _apply_highlight, _core, _project, served  # noqa: F401
from tests.test_excerpts_m2 import _call


def _put(base: str, items: list, rev: int = 0, status: str = "DRAFT") -> tuple[int, dict]:
    return _call("PUT", f"{base}/v1/daily/{DAY}", {"status": status, "expected_revision": rev, "items": items})


def test_edit_text_and_add_item_with_server_derived_why(served):
    core, base = served
    pid = _project(core)
    eid = _apply_highlight(core, intent="INSIGHT")
    status, body = _put(base, [{"text": "drafted", "source": {"kind": "PROJECT", "ref": pid}}])
    assert status == 200, body
    first = body["plan"]["items"][0]
    status, body = _put(base, [
        {"id": first["id"], "text": "  edited text  ", "source": {"kind": "PROJECT", "ref": pid}, "why": "forged"},
        {"text": "my own item", "source": {"kind": "EXCERPT", "ref": eid}, "why": "forged"},
    ], rev=1, status="CONFIRMED")
    assert status == 200, body
    a, b = body["plan"]["items"]
    assert a["id"] == first["id"] and a["text"] == "edited text" and a["why"] == "來自你的專案「Studio launch」"
    assert b["text"] == "my own item" and b["why"].startswith("來自你的重點「keep six months")
    assert body["plan"]["revision"] == 2


def test_text_is_required_and_bounded(served):
    core, base = served
    src = {"kind": "PROJECT", "ref": _project(core)}
    assert _put(base, [{"text": "   ", "source": src}])[1]["error"] == "text_required"
    assert _put(base, [{"text": "x" * 201, "source": src}])[1]["error"] == "text_too_long"
    assert _put(base, [{"text": "x" * 200, "source": src}])[0] == 200


def test_unknown_or_foreign_source_is_not_found(served):
    core, base = served
    assert _put(base, [{"text": "x", "source": {"kind": "PROJECT", "ref": "ctx_nope"}}])[1]["error"] == \
        "source_not_found"
    assert _put(base, [{"text": "x", "source": {"kind": "EXCERPT", "ref": "exc_nope"}}])[1]["error"] == \
        "source_not_found"
    foreign = core.personal_context.create(category="PROJECT", title="f", content="f", workspace_id="ws.other").id
    assert _put(base, [{"text": "x", "source": {"kind": "PROJECT", "ref": foreign}}])[1]["error"] == \
        "source_not_found"
    deleted = _apply_highlight(core)
    core.excerpts.delete(deleted, workspace_id=WS, expected_revision=1)
    assert _put(base, [{"text": "x", "source": {"kind": "EXCERPT", "ref": deleted}}])[1]["error"] == \
        "source_not_found"


def test_free_form_and_fourth_item_refused(served):
    core, base = served
    pid = _project(core)
    assert _put(base, [{"text": "free form"}])[1]["error"] == "invalid_source"
    assert _put(base, [{"text": "x", "source": {"kind": "TASK", "ref": pid}}])[1]["error"] == "invalid_source"
    assert _put(base, [{"text": "x", "source": None}])[1]["error"] == "invalid_source"
    four = [{"text": f"x{n}", "source": {"kind": "PROJECT", "ref": pid}} for n in range(4)]
    assert _put(base, four)[1]["error"] == "too_many_items"
    assert _call("GET", f"{base}/v1/daily/{DAY}")[1]["plan"] is None  # nothing refused was stored


def test_sources_lists_projects_then_newest_highlights(served, tmp_path):
    core, base = served
    assert _call("GET", f"{base}/v1/daily/sources")[1] == {"ok": True, "sources": []}
    pid = _project(core)
    core.personal_context.create(category="PROJECT", title="guess", content="x", origin="INFERRED", workspace_id=WS)
    e1 = _apply_highlight(core, intent="INSIGHT")
    e2 = _apply_highlight(core)
    status, body = _call("GET", f"{base}/v1/daily/sources")
    assert status == 200, body
    assert [(s["kind"], s["ref"]) for s in body["sources"]][0] == ("PROJECT", pid)
    assert {s["ref"] for s in body["sources"][1:]} == {e1, e2} and len(body["sources"]) == 3
    assert body["sources"][0]["label"] == "Studio launch"
    assert body["sources"][1]["label"] == "keep six months of runway"
    assert not (tmp_path / "daily" / "plans.jsonl").exists()


def test_missing_or_null_text_is_required_and_non_text_is_refused(served):
    core, base = served
    src = {"kind": "PROJECT", "ref": _project(core)}
    assert _put(base, [{"source": src}])[1]["error"] == "text_required"
    assert _put(base, [{"text": None, "source": src}])[1]["error"] == "text_required"
    assert _put(base, [{"text": 5, "source": src}])[1]["error"] == "text_must_be_text"


def test_edited_project_is_followed_to_its_live_version(served):
    core, base = served
    pid = _project(core)
    status, body = _put(base, [{"text": "ship", "source": {"kind": "PROJECT", "ref": pid}}])
    item = body["plan"]["items"][0]
    v2 = core.personal_context.update_supersede(pid, title="Studio launch v2").id
    v3 = core.personal_context.update_supersede(v2, title="Studio launch v3").id
    # the client still holds the old ref: unchanged and new items both resolve forward
    status, body = _put(base, [{"id": item["id"], "text": "ship", "source": {"kind": "PROJECT", "ref": pid}},
                               {"text": "new", "source": {"kind": "PROJECT", "ref": pid}}], rev=1,
                        status="CONFIRMED")
    assert status == 200, body
    assert [i["source"]["ref"] for i in body["plan"]["items"]] == [v3, v3]
    assert body["plan"]["items"][0]["why"] == "來自你的專案「Studio launch v3」"


def test_unchanged_item_with_a_deleted_source_can_still_be_saved(served):
    core, base = served
    eid = _apply_highlight(core)
    pid = _project(core)
    src = {"kind": "EXCERPT", "ref": eid}
    status, body = _put(base, [{"text": "use it", "source": src}])
    item = body["plan"]["items"][0]
    core.excerpts.delete(eid, workspace_id=WS, expected_revision=1)
    # unchanged (same id, kind, ref, text): kept as stored, so the plan confirms
    keep = {"id": item["id"], "text": "use it", "source": src}
    status, body = _put(base, [keep, {"text": "more", "source": {"kind": "PROJECT", "ref": pid}}], rev=1,
                        status="CONFIRMED")
    assert status == 200, body
    assert body["plan"]["items"][0]["source"] == src and body["plan"]["items"][0]["why"] == item["why"]
    # a changed text, or a new item on that source, must still resolve
    assert _put(base, [{**keep, "text": "changed"}], rev=2)[1]["error"] == "source_not_found"
    assert _put(base, [{"text": "use it", "source": src}], rev=2)[1]["error"] == "source_not_found"
