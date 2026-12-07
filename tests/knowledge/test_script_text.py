"""SAI-516: text in a page's JavaScript data, and reading a stored original again."""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from sai.connectors.web import extract
from sai.connectors.web.extract import extract_page
from sai.connectors.web.script_data import ScriptText
from sai.knowledge.source_alias import HUMAN_SUPPLIED
from tests.knowledge.test_intake_collection import WS, build, by_path, http, page, post, put
from tests.knowledge.test_archive_export import _region
from tests.test_intake_growth_consent_001 import server  # noqa: F401
from tests.test_lib_activate_growth_grant_001 import preview_and_grant

SHELL = "<html><head><title>燈塔筆記</title></head><body><h1>燈塔筆記</h1><p>這一頁的章節由程式畫出來。</p>%s</body></html>"


def read(script: str, kind: str = "", body: str = "") -> str:
    return extract_page(SHELL % f"{body}<script type=\"{kind}\">{script}</script>", document=True).text


def blocks(text: str) -> list[str]:
    return text.split("\n\n")


def test_a_record_stays_one_block_with_its_title_first():
    text = read("""
      var CH=[[1,'守燈人的作息',['日落前三十分鐘點燈','每兩小時巡一次油量'],'冬天的夜比較長，要多備一桶油。','#c96'],
              [2,'霧號的用法',['能見度低於一海里就鳴笛'],'先確認風向再開機器。','#369']];
      draw(CH);""")
    assert blocks(text)[-3:] == [
        "## 網頁互動內容 1",
        "守燈人的作息／1\n- 日落前三十分鐘點燈\n- 每兩小時巡一次油量\n冬天的夜比較長，要多備一桶油。",
        "霧號的用法／2\n- 能見度低於一海里就鳴笛\n先確認風向再開機器。",
    ]


@pytest.mark.parametrize("answers, marked", [
    ((0, 1), ("紅色", "海圖")),
    ((1, 1), ("白色", "海圖")),
    ((1, 2), ("紅色", "海圖")),
    ((0, 2), None),
], ids=["from_0", "never_0", "from_1", "unclear"])
def test_a_question_keeps_its_options_and_answer(answers, marked):
    text = read("const QUIZ=[{q:'燈塔的左側燈是什麼顏色？',o:['紅色','白色'],a:%d,why:'左紅右綠是國際規則。'},"
                "{q:'夜裡先看哪一張圖？',o:['星圖','海圖'],a:%d,why:'海圖有燈質的記號。'}];" % answers)
    found = [b for b in blocks(text) if "？" in b]
    assert len(found) == 2 and all("- " in b and "。" in b for b in found)
    assert [f"（網頁標示的答案：{m}）" in b for b, m in zip(found, marked or ("紅色", "海圖"))] == [bool(marked)] * 2


def test_expressions_are_left_out_and_their_neighbours_stay():
    text = read("var a=[{t:'潮汐表的讀法',d:make('不會執行的字串'),n:`水位 ${level()} 公尺`,s:'先找到當天'+'的高潮時間'}];")
    assert "潮汐表的讀法" in text and "先找到當天的高潮時間" in text
    assert "不會執行" not in text and "level" not in text and "公尺" not in text


def test_escapes_markup_and_lone_surrogates():
    text = read(r"var a=['燈塔的光<b>很亮</b>😀','壞掉的半個字 \uD83D 還是讀得到，這一句夠長。'];")
    assert "燈塔的光很亮\U0001f600" in text and "<b>" not in text
    text.encode("utf-8")


def test_text_the_page_shows_is_not_repeated():
    line = "這句話已經寫在網頁上，程式裡又放了一次同樣的內容。"
    assert read(f"var a=['{line}'];", body=f"<p>{line}</p>").count(line) == 1


def test_json_and_code_add_no_text():
    story = "框架狀態裡的文字，網頁沒有顯示，也不應該進到檔案庫裡。"
    data = json.dumps({"a": [story] * 3}, ensure_ascii=False)
    plain = read("")
    assert read(data, "application/json") == read(data, "application/ld+json") == plain
    assert read("const o={display:'none',color:'#fff',cls:'btn btn-primary'};var m={ok:'確定',no:'取消'};") == plain


def test_a_chat_link_keeps_its_present_text():
    html = SHELL % "<script>var a=['只在程式裡的一段很長的中文內容，給檔案匯入讀。'];</script>"
    assert "只在程式裡" not in extract_page(html).text


@pytest.mark.parametrize("code", [
    "[" * 200_000, "{a:" * 100_000, "x=['標題" + "<a " * 60_000 + "']", "`${" * 60_000, "/" * 200_000, "'\\" * 100_000,
    "x=['標題" + "<!--" * 50_000 + ">']",
], ids=["arrays", "objects", "tags", "templates", "slashes", "escapes", "comments"])
def test_hostile_code_is_read_in_linear_time(code):
    started = time.perf_counter()
    read(code)
    assert time.perf_counter() - started < 10


NEW = "<script>var CH=[['石造燈塔的由來','港口先有木造燈塔，後來才改成石造的。'],['守燈人的日記','每天寫下風向、油量和經過的船。']];</script>"


def test_much_text_left_in_scripts_is_reported(tmp_path: Path):
    lines = "".join(f"show('第{n}段說明還留在程式呼叫裡，沒有人讀得到它的內容。'+x);" for n in range(40))
    svc, cid = build(tmp_path, {"a.html": (SHELL % f"<script>{lines}</script>").encode(),
                                "b.html": (SHELL % NEW).encode()})
    items = by_path(svc.inventory(cid, WS))
    assert any("stay in the page's scripts" in w for w in items["a.html"]["warnings"])
    assert items["b.html"]["warnings"] == []


def test_reread_updates_an_active_source_in_place(server, monkeypatch):  # noqa: F811
    core, base, router = server
    _status, body = post(base, "/v1/collections", {"name": "港口"})
    cid = body["collection"]["id"]
    put(base, cid, "港口/a.html", (SHELL % NEW).encode())
    put(base, cid, "港口/b.html", page("沒有程式", "這一頁的文字都在網頁上"))
    with monkeypatch.context() as before:
        before.setattr(extract, "read_scripts", lambda *a: ScriptText())
        assert post(base, f"/v1/collections/{cid}/inventory", {})[0] == 200
    _status, body = post(base, f"/v1/collections/{cid}/release", {})
    old_run = by_path(body["collection"])["a.html"]["run_id"]
    old_id = f"source.ingest.{old_run}"
    core.library.rename(old_id, "我的燈塔")
    core.source_aliases.add(workspace_id=core.workspace_id, source_id=old_id, alias="港口書", actor="owner",
                            supplied_by=HUMAN_SUPPLIED)
    region = _region(core.library, "航海")
    core.library.move_to_region(old_id, region)

    status, body = post(base, f"/v1/collections/{cid}/reread", {})
    new_run = f"{old_run}-r2"
    new_id = f"source.ingest.{new_run}"
    assert status == 200 and body["reread"] == [new_run] and body["failed"] == []
    assert [s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id) if s.id in (old_id, new_id)] == [old_id]

    grant = preview_and_grant(base, [new_run])
    _status, body = post(base, f"/v1/collections/{cid}/release", {"grant_id": grant["id"]})
    assert body["activated"] == [new_run] and [g["ran"] for g in body["growth"]] == [True]
    assert len(router.providers["qwen"].calls) == 1

    active = {s.id: s for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    assert new_id in active and old_id not in active
    assert active[new_id].metadata["independence_key"] == old_id
    assert [s["id"] for s in core.library.list_sources(q="守燈人的日記")] == [new_id]
    shown = core.library.page(new_id)
    assert shown["title"] == "我的燈塔" and shown["original_title"] == "燈塔筆記"
    assert [r["id"] for r in shown["revisions"]] == [old_id, new_id]
    assert core.source_aliases.find_sources(workspace_id=core.workspace_id, alias="港口書") == [new_id]
    assert shown["primary_region"]["id"] == region
    assert http("GET", f"{base}/v1/library/sources/{quote(old_id)}")[0] == 200

    status, body = post(base, f"/v1/collections/{cid}/reread", {})
    assert status == 200 and body["reread"] == []
    assert post(base, f"/v1/collections/{cid}/release", {})[1]["activated"] == []
