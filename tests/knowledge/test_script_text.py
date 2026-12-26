"""SAI-516: text in a page's JavaScript data, and reading a stored original again."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from sai.connectors.web import extract, script_data
from sai.connectors.web.extract import extract_page
from sai.connectors.web.script_data import ScriptText
from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasStore
from sai.runtime.refine_structure import has_clear_structure, structure_counts
from tests.knowledge import test_auto_growth as auto_growth_fixtures
from tests.knowledge.test_archive_export import _region
from tests.knowledge.test_auto_growth import drain, states, turn_on
from tests.knowledge.test_intake_collection import WS, build, by_path, http, page, post, put

server = auto_growth_fixtures.server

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
    first, second = answers
    text = read(
        f"const QUIZ=[{{q:'燈塔的左側燈是什麼顏色？',o:['紅色','白色'],a:{first},why:'左紅右綠是國際規則。'}},"
        f"{{q:'夜裡先看哪一張圖？',o:['星圖','海圖'],a:{second},why:'海圖有燈質的記號。'}}];"
    )
    found = [b for b in blocks(text) if "？" in b]
    assert len(found) == 2 and all("- " in b and "。" in b for b in found)
    assert [f"（網頁標示的答案：{m}）" in b for b, m in zip(found, marked or ("紅色", "海圖"))] == [bool(marked)] * 2
    assert all(("（網頁沒有標示答案）" in b) is not bool(marked) for b in found)


@pytest.mark.parametrize(
    "script, lines",
    [
        (
            (
                "var S=[['霧很濃，你看不到岸邊。',['鳴霧號','關燈'],0,'先讓船聽見。','#c96'],"
                "['油量只剩一桶。',['照常點燈','先通知補給'],1,'補給要兩天。','#369']];"
            ),
            ["鳴霧號", "先通知補給"],
        ),
        (
            "var S=[['霧很濃時先做哪件事？',1,'第一章',['關燈','鳴霧號']],['油量不足先做哪件事？',0,'第二章',['通知補給','照常點燈']]];",
            ["鳴霧號", "通知補給"],
        ),
        ("var S=[{q:'選出兩種霧號訊號',options:['長音','短音','歌聲'],a:[0,1]}];", ["長音、短音"]),
        ("var S=[{q:'選出霧號的用途',options:['警告船隻','叫人吃飯'],a:'B'}];", ["叫人吃飯"]),
    ],
    ids=["no_question_mark", "answer_before_options", "two_answers", "letter"],
)
def test_a_quiz_is_known_by_its_shape(script, lines):
    text = read(script)
    assert [ln[9:-1] for ln in text.split("\n") if ln.startswith("（網頁標示的答案：")] == lines


def test_options_without_an_answer_say_so():
    text = read("var S=[{q:'守燈人最怕哪一種天氣狀況？',options:['濃霧','晴天'],a:pick()}];")
    assert "- 晴天\n（網頁沒有標示答案）" in text


@pytest.mark.parametrize("script", [
    "var S=[{q:'燈塔的光可以穿過整座山',a:false},{q:'燈塔的光會被濃霧擋住',a:true}];",
    "var S=[{q:'燈塔的光可以穿過整座山',a:0},{q:'燈塔的光會被濃霧擋住',a:1}];",
    "var S=[['燈塔的光可以穿過整座山',0,'山會擋住所有的光線。'],['燈塔的光會被濃霧擋住',1,'水滴會散射光線。']];",
    "var S=[{q:'下面哪一句說得對',list:[{t:'燈塔的光可以穿過整座山',ok:false},{t:'燈塔的光會被濃霧擋住',ok:true}]}];",
], ids=["boolean", "named_0_1", "0_1_in_a_row", "options_with_a_flag"])
def test_a_statement_keeps_its_verdict(script):
    text = read(script)
    assert "燈塔的光可以穿過整座山（網頁標示：否）" in text and "燈塔的光會被濃霧擋住（網頁標示：是）" in text


def test_a_list_of_myths_keeps_its_label_or_stays_out():
    items = "['燈塔只在夜裡有用','守燈人都不睡覺','霧號可以嚇走鯨魚']"
    page = SHELL % "<script>%s</script>"
    labelled = read(items + ".forEach(function(m){add('<s>'+m+'</s><small>迷思</small>')});")
    assert "## 網頁互動內容 1：迷思\n\n迷思：\n- 燈塔只在夜裡有用" in labelled
    assert "迷思" in read(f"const L={items};L.forEach(m=>add('迷思：'+m));")
    hinted = extract_page(page % (items + ".forEach(m=>box('#mythGrid',m));"), document=True)
    assert "燈塔只在夜裡有用" not in hinted.text and hinted.unread_chars >= 20
    assert "迷思" not in read(f"const L={items};L.forEach(m=>add(m.x?'迷思':'',m));")


def test_keys_that_judge_and_button_words_are_written():
    data = "var P={good:{items:[['窗戶朝向大海的方向','可以看見船隻。']]},bad:{items:[['窗戶正對著一面山壁','什麼都看不見。']]}};"
    assert "bad：窗戶正對著一面山壁" in read(data)
    buttons = "<button data-p=\"good\">好位置</button><button class=\"x\" data-p=\"bad\">壞位置</button>"
    assert "壞位置：窗戶正對著一面山壁" in read(data, body=buttons)


def test_numbers_for_a_drawing_are_left_out_and_chapters_stay():
    text = read("var C=[['晴天的能見度',90,'約 90%',100],['濃霧的能見度',2,'幾乎沒有',100]];"
                "var H=[['守燈人的作息','湯姆',3,'他每天寫日記。'],['霧號的保養','安娜',7,'她每週上油。']];"
                "var M=[{n:4,x:95,y:20,t:'從港口走到燈塔的山路要經過兩座木橋'}];")
    assert "晴天的能見度／約 90%\n" in text and "守燈人的作息／湯姆／3" in text
    assert "從港口走到燈塔的山路要經過兩座木橋／4" in text and "95" not in text


def test_a_code_list_repeated_in_records_is_left_out():
    text = read("var C=[['霧號的由來與用途','從前的水手靠它回港。',['who','why']],"
                "['燈塔的由來與用途','從前的漁民靠它避開暗礁。',['who','why']]];")
    assert "從前的水手靠它回港。" in text and "why" not in text


def test_text_that_was_read_is_not_counted_as_unread():
    story = "\\n\\n".join(f"第{n}天，守燈人寫下風向、油量和經過的船。" for n in range(30))
    page = extract_page(SHELL % f"<script>var a=['{story}'];</script>", document=True)
    assert "第29天" in page.text and page.unread_chars == 0


def test_script_text_past_the_limit_is_unread(monkeypatch):
    monkeypatch.setattr(script_data, "MAX_CODE", 60)
    page = extract_page(SHELL % ("<script>var a=['開頭的這一段守燈人日記有讀到，因為它在上限裡。'];" + " " * 60
                                 + "var b=['後面的這一段沒有讀到'];</script>"), document=True)
    assert "開頭的這一段" in page.text and "後面的這一段" not in page.text and page.unread_chars == 10


PAIR = """'<p class="bad">'+s[0]+'</p><p class="good">'+s[1]+'</p>'"""
ROWS = "[['快點把燈打開！','天黑了，麻煩你點燈。','第二章'],['霧號壞了都怪你','我們一起看看霧號哪裡壞了','第五章']]"


@pytest.mark.parametrize("script, labelled", [
    (f"var L={ROWS};L.forEach(function(s,i){{add({PAIR})}});", True),
    (f"{ROWS}.map(s=>{PAIR});", True),
    (f"var L={ROWS};function mk(box,rows){{rows.forEach(function(s){{add({PAIR})}})}}mk($('#a'),L);", True),
    (f"var L={ROWS};L.forEach(function(r){{add({PAIR})}});", False),
    (f"var L={ROWS};L.forEach(function(s){{add(s[2]?{PAIR}:'')}});", False),
    (f"var L={ROWS};L.forEach(function(s){{add('<p class=\"bad\">'+s[0]+'</p>')}});", False),
    (f"var L={ROWS};var M=[1];M.forEach(function(s){{add({PAIR})}});", False),
], ids=["named", "in_place", "passed_to_a_function", "other_item", "conditional", "only_bad", "other_list"])
def test_a_struck_out_sentence_and_its_better_version_are_labelled(script, labelled):
    text = read(script)
    assert ("不要這樣說：快點把燈打開！／改成：天黑了，麻煩你點燈。／第二章" in text) is labelled
    assert "快點把燈打開！" in text and text.count("不要這樣說：") == 2 * labelled


def test_a_string_joined_to_a_name_stays_in_its_list():
    text = read("var CL='<i>作者說法</i>';var A=[['來訪的三種船隻',['漁船：每天都來（約六成'+CL+'）','貨船：每月來'+n+'次','客船：很少來'+f()]]];")
    assert "- 漁船：每天都來（約六成 作者說法 ）\n- 貨船：每月來…次" in text and "客船" not in text
    changed = read("var CL='甲';CL='乙';var A=['守燈人每天寫日記，也記下經過的船隻'+CL];")
    assert "經過的船隻…" in changed


def test_chapter_numbers_after_lists_are_not_answers():
    rows = ",".join(f"['守燈人的第{n}個習慣',['先看風向{n}','再看油量{n}','最後點燈{n}'],{n}]" for n in (1, 2, 3))
    text = read(f"var T=[{rows}];")
    assert "守燈人的第2個習慣" in text and "答案" not in text and "測驗" not in text


@pytest.mark.parametrize("heading, kept", [
    ("網頁互動內容 3", ""), ("網頁互動內容 12：測驗", ""), ("網頁互動內容 3：迷思", "迷思"), ("## 網頁互動內容 3：測驗", "## "),
    ("網頁互動內容 3 的設計", "網頁互動內容 3 的設計"), ("測驗", "測驗"),
])
def test_only_the_words_the_page_wrote_are_its_heading(heading, kept):
    assert script_data.page_heading(heading) == kept


def test_generated_headings_are_not_chapters():
    rows = "".join(f"var a{n}=['{'守燈人每天寫下風向和油量，' * 20}第{n}則'];" for n in range(6))
    body = [b for b in blocks(read(rows)) if not b.startswith("#")]
    segments = [{"text": t, "heading": f"網頁互動內容 {n}"} for n, t in enumerate(body, 1)]
    assert len(segments) > 5 and structure_counts(segments)["headings"] == 0 and not has_clear_structure(segments)


def test_an_alias_moves_in_one_row(tmp_path: Path):
    store = SourceAliasStore(persist_dir=tmp_path)
    row = store.add(workspace_id=WS, source_id="s1", alias="港口書", actor="owner", supplied_by=HUMAN_SUPPLIED)
    before = len(store.file_path().read_text(encoding="utf-8").splitlines())
    store.move(workspace_id=WS, alias_id=row.alias_id, source_id="s2", actor="reread")
    assert len(store.file_path().read_text(encoding="utf-8").splitlines()) == before + 1
    assert SourceAliasStore(persist_dir=tmp_path).find_sources(workspace_id=WS, alias="港口書") == ["s2"]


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


def old_reader_import(base, monkeypatch) -> str:
    _status, body = post(base, "/v1/collections", {"name": "港口"})
    cid = body["collection"]["id"]
    put(base, cid, "港口/a.html", (SHELL % NEW).encode())
    put(base, cid, "港口/b.html", page("沒有程式", "這一頁的文字都在網頁上"))
    with monkeypatch.context() as before:
        before.setattr(extract, "read_scripts", lambda *a: ScriptText())
        assert post(base, f"/v1/collections/{cid}/inventory", {})[0] == 200
    return cid


def test_reread_updates_an_active_source_in_place(server, monkeypatch):
    core, base, router = server
    cid = old_reader_import(base, monkeypatch)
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

    turn_on(base, backfill=True)
    _status, body = post(base, f"/v1/collections/{cid}/release", {})
    assert body["activated"] == [new_run]
    drain(core)
    assert len(router.providers["qwen"].steps) == 4, "the new version and the other file"
    assert core.auto_growth.queue().items[f"growth:{old_id}"]["reason"] == "source_replaced"
    assert states(base, new_id) == ("done", "done")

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


@pytest.mark.parametrize("released", [False, True])
def test_a_reread_file_moved_to_personal_leaves_with_every_version(server, monkeypatch, released):
    core, base, _router = server
    cid = old_reader_import(base, monkeypatch)
    _status, body = post(base, f"/v1/collections/{cid}/release", {})
    old_id = f"source.ingest.{by_path(body['collection'])['a.html']['run_id']}"
    assert post(base, f"/v1/collections/{cid}/reread", {})[1]["reread"]
    if released:
        assert post(base, f"/v1/collections/{cid}/release", {})[1]["activated"]
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {"a.html": "personal"}})[0] == 200
    gone = {old_id, f"{old_id}-r2"}
    assert not gone & {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    assert not gone & {s["id"] for s in core.library.list_sources()}
    assert gone <= core.library.withdrawn_ids(core.workspace_id)


def test_releases_at_the_same_time_end_with_the_new_text_active(server, monkeypatch):
    core, base, _router = server
    cid = old_reader_import(base, monkeypatch)
    _status, body = post(base, f"/v1/collections/{cid}/release", {})
    old_run = by_path(body["collection"])["a.html"]["run_id"]
    post(base, f"/v1/collections/{cid}/reread", {})
    answers = []
    calls = [f"/v1/collections/{cid}/release"] * 3 + [f"/v1/knowledge/{old_run}-r2/activate"] * 2
    threads = [threading.Thread(target=lambda path=path: answers.append(post(base, path, {}))) for path in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [status for status, _b in answers] == [200] * 5, answers
    assert sum(len(b.get("activated") or []) for _s, b in answers if isinstance(b.get("activated"), list)) == 1
    active = {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    assert f"source.ingest.{old_run}-r2" in active and f"source.ingest.{old_run}" not in active
