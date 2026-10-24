"""SELF-DOCUMENT-001 — "Sai 怎麼看我", the editable Self document.

Spec: SAI_SELF_DOCUMENT_SPEC_zh-TW.md §2–§11. Mock or stub providers only;
no real data, no network. W1: two Workspaces share one synthetic SAI_ROOT.
"""

from __future__ import annotations

import json

from sai.paths import get_sai_root
from sai.runtime.self_document import (
    AUTHOR_OWNER,
    SelfNarrative,
    SelfNarrativeStore,
    check_cites,
    split_sentences,
)

A, B = "workspace.a", "workspace.b"


# ------------------------------------------------- a. store + cites check


def test_store_appends_to_its_own_file_and_latest_per_workspace_category_wins():
    store = SelfNarrativeStore()
    first = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="one [ctx_aaaaaaaaaaaa]"))
    store.append(SelfNarrative(workspace_id=B, category="PROFILE", text="b's"))
    second = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="two", supersedes=first.id))
    path = get_sai_root() / "data" / "context" / "narratives.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in rows] == ["one [ctx_aaaaaaaaaaaa]", "b's", "two"]  # append-only
    assert all(r["workspace_id"] in (A, B) for r in rows)
    reloaded = SelfNarrativeStore()
    assert reloaded.latest(A, "PROFILE").id == second.id
    assert reloaded.latest(B, "PROFILE").text == "b's"
    assert reloaded.latest(A, "GOAL") is None
    # Not the Personal Context file.
    assert not (path.parent / "items.jsonl").exists()


def test_split_sentences_keeps_trailing_cites_with_their_sentence():
    text = "你重視安靜。[ctx_aaaaaaaaaaaa] 你喜歡早起[ctx_bbbbbbbbbbbb]！\n沒有引用的一句。You read 3.5 books. [ctx_aaaaaaaaaaaa]"
    assert split_sentences(text) == [
        "你重視安靜。[ctx_aaaaaaaaaaaa]",
        "你喜歡早起[ctx_bbbbbbbbbbbb]！",
        "沒有引用的一句。",
        "You read 3.5 books. [ctx_aaaaaaaaaaaa]",
    ]


def test_cites_check_drops_uncited_and_unknown_ids():  # §10 test 2 (unit part)
    allowed = {"ctx_aaaaaaaaaaaa", "ctx_bbbbbbbbbbbb"}
    text = ("你重視安靜。[ctx_aaaaaaaaaaaa] 這句沒有引用。"
            "這句只引用了別段的項目。[ctx_cccccccccccc] 你喜歡早起[ctx_bbbbbbbbbbbb][ctx_cccccccccccc]。")
    out = check_cites(text, allowed)
    assert out.kept == 2 and out.dropped == 2
    assert out.cites == ["ctx_aaaaaaaaaaaa", "ctx_bbbbbbbbbbbb"]
    assert "ctx_cccccccccccc" not in out.text and "沒有引用" not in out.text
    nothing = check_cites("全部都沒有引用。真的沒有。", allowed)
    assert nothing.kept == 0 and nothing.text == "" and nothing.dropped == 2


def test_cites_check_caps_the_text_at_600_characters():
    long = "長" * 400 + "。[ctx_aaaaaaaaaaaa]"
    out = check_cites(long + long, {"ctx_aaaaaaaaaaaa"})
    assert out.kept == 1 and out.dropped == 1 and len(out.text) <= 600


def test_owner_rows_round_trip():
    store = SelfNarrativeStore()
    store.append(SelfNarrative(workspace_id=A, category="VALUE", text="mine", author=AUTHOR_OWNER,
                               provenance="manual", lifecycle="CONFIRMED"))
    n = SelfNarrativeStore().latest(A, "VALUE")
    assert (n.author, n.provenance, n.lifecycle) == ("OWNER", "manual", "CONFIRMED")
