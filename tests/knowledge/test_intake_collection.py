from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.cognition.universe import UniverseRef
from sai.erase import is_link
from sai.knowledge.ingestion.collection import (
    CollectionError,
    CollectionService,
    clean_path,
)
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_router import WorldRouterOutcome
from tests.test_runtime_chat_003a import http
from tests.test_runtime_chat_003b import make_pdf, scanned_pdf

WS = "workspace.local-default"


def page(title: str, body: str, imgs: tuple[str, ...] = ()) -> bytes:
    tags = "".join(f'<img src="{src}" alt="圖 {i}">' for i, src in enumerate(imgs))
    filler = "這一段說明書裡的重點，讓頁面有足夠的正文可以讀。" * 8
    return (
        f"<html><head><title>{title}</title></head><body><nav>NAV</nav><h1>{title}</h1>"
        f"<p>{body} {filler}</p>{tags}</body></html>"
    ).encode()


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64

FILES = {
    "drop/Course/01 intro.pdf": make_pdf(["Lesson one covers prompts and video workflows in detail."]),
    "drop/Course/02 voice.pdf": make_pdf(["Lesson two covers cloning a voice and lip sync steps."]),
    "drop/Course/03 scan.pdf": scanned_pdf(),
    "drop/Books/定價精華.html": page(
        "定價精華｜某作者", "定價的三個原則", ("figs/c0.jpg", "figs/c1.jpg", "figs/missing.jpg")
    ),
    "drop/Books/故事精華.html": page("故事精華｜另一位作者", "故事行銷"),
    "drop/Books/figs/c0.jpg": JPEG,
    "drop/Books/figs/c1.jpg": JPEG,
    "drop/Books/stray.jpg": JPEG,
    "drop/Books/notes.docx": b"PK\x03\x04 not really",
    "drop/Evelyn_執行路線圖.html": page("Evelyn 課程執行路線圖", "六個階段"),
    "drop/IG萃取/allymeili-腳本拆解.md": "# Hook 拆解\n\n## 數據\n\n哪種 Hook 表現最好。".encode(),
    "drop/喜歡的貼文風格/s1.jpg": JPEG,
}


def feed(data: bytes):
    def stream(sink):
        for i in range(0, len(data), 4096):
            sink(data[i:i + 4096])
        return len(data)
    return stream


def build(tmp_path: Path, files: dict[str, bytes] = FILES) -> tuple[CollectionService, str]:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "初始養分")["id"]
    for path, data in files.items():
        svc.add_file(cid, WS, path, feed(data))
    return svc, cid


def by_path(view: dict) -> dict[str, dict]:
    return {i["path"]: i for i in view["items"]}


def test_inventory_stages_readable_and_reports_the_rest(tmp_path: Path):
    svc, cid = build(tmp_path)
    view = svc.inventory(cid, WS)
    s = view["summary"]
    assert view["status"] == "INVENTORIED"
    assert s["readable"] == 6
    assert s["unreadable"] == {"pdf_no_text_layer": 1}
    assert s["unsupported"] == {"image_not_knowledge": 1, "type_unsupported": 1}
    assert s["figures"] == 2
    assert all(p["reason"] for p in s["problems"])
    assert sorted(s["personal"]) == ["Evelyn_執行路線圖.html", "IG萃取/allymeili-腳本拆解.md", "喜歡的貼文風格/s1.jpg"]

    items = by_path(view)
    assert items["Books/figs/c0.jpg"]["figure_of"] == ["Books/定價精華.html"]
    assert items["Course/03 scan.pdf"]["reason"] == "pdf_no_text_layer"
    folders = {f["name"]: f for f in s["folders"]}
    assert set(folders) == {"", "Books", "Course", "IG萃取", "喜歡的貼文風格"}
    assert folders["Books"]["topics"][:3] == ["Books", "定價精華", "故事精華"]
    assert folders["Course"]["readable"] == 2

    for item in items.values():
        if item["status"] == "STAGED":
            manifest = json.loads((tmp_path / "staging" / item["run_id"] / "manifest.json").read_text(encoding="utf-8"))
            assert manifest["status"] == "STAGED" and manifest["staging_scope"]["kind"] == "staging"
            assert not item.get("activated")


def test_figures_are_attached_to_their_html_source(tmp_path: Path):
    svc, cid = build(tmp_path)
    item = by_path(svc.inventory(cid, WS))["Books/定價精華.html"]
    bundle = (tmp_path / "staging" / item["run_id"] / "staged_bundle.yaml").read_text(encoding="utf-8")
    import yaml

    figs = yaml.safe_load(bundle)["sources"][0]["metadata"]["figures"]
    assert figs[0] == {"path": "Books/figs/c0.jpg", "src": "figs/c0.jpg", "alt": "圖 0", "present": True}
    assert figs[2]["present"] is False
    assert item["figures"] == 3


def test_one_document_is_one_independence_key(tmp_path: Path):
    svc, cid = build(tmp_path)
    items = by_path(svc.inventory(cid, WS))
    intro, voice = items["Course/01 intro.pdf"], items["Course/02 voice.pdf"]
    assert intro["independence_key"] == f"source.ingest.{intro['run_id']}"
    assert intro["independence_key"] != voice["independence_key"]


def test_confirm_writes_personal_context_candidates_and_respects_moves(tmp_path: Path):
    svc, cid = build(tmp_path)
    svc.inventory(cid, WS)
    with pytest.raises(CollectionError) as early:
        svc.activation_targets(cid, WS, None)
    assert early.value.code == "triage_not_confirmed"

    pc = PersonalContextStore(persist=False)
    view = svc.confirm(cid, WS, {"IG萃取/allymeili-腳本拆解.md": "knowledge", "Books/故事精華.html": "personal"}, pc)
    items = by_path(view)
    assert sorted(view["summary"]["personal"]) == ["Books/故事精華.html", "Evelyn_執行路線圖.html", "喜歡的貼文風格/s1.jpg"]
    made = {i.metadata["collection_path"]: i for i in pc.list_active(workspace_id=WS)}
    assert set(made) == set(view["summary"]["personal"])
    assert made["Evelyn_執行路線圖.html"].category == "PROJECT"
    assert all(i.lifecycle == "CANDIDATE" for i in made.values())
    style = made["喜歡的貼文風格/s1.jpg"]
    assert style.category == "PREFERENCE" and "style reference image" in style.content and "喜歡的貼文風格/s1.jpg" in style.content
    assert items["IG萃取/allymeili-腳本拆解.md"]["route"] == "knowledge"

    targets = svc.activation_targets(cid, WS, "Course")
    assert [t["path"] for t in targets] == ["Course/01 intro.pdf", "Course/02 voice.pdf"]
    everything = {t["path"] for t in svc.activation_targets(cid, WS, None)}
    # Sai triaged Evelyn's plan as Personal: it is active too (ADR-134 point 10). The Owner's move keeps Books out.
    assert {"Evelyn_執行路線圖.html", "IG萃取/allymeili-腳本拆解.md"} <= everything
    assert "Books/故事精華.html" not in everything


def test_a_file_confirmed_as_personal_on_the_card_is_not_activated_later(tmp_path: Path):
    svc, cid = build(tmp_path)
    svc.inventory(cid, WS)
    plan = "Evelyn_執行路線圖.html"
    # Sai triaged it and nobody confirmed anything: active on arrival (ADR-134 point 10).
    assert plan in {t["path"] for t in svc.knowledge_targets(cid, WS)}
    svc.confirm(cid, WS, {}, PersonalContextStore(persist=False))
    assert plan in {t["path"] for t in svc.activation_targets(cid, WS, None)}

    # The card sent only the routes the person changed, and stored no record of who chose the rest.
    state = svc._load(cid, WS)
    for item in state["items"]:
        item.pop("route_by", None)
    svc._save(state)
    old = by_path(svc.get(cid, WS))[plan]
    assert old["route"] == old["route_proposed"] == "personal" and old["personal_context_id"]
    for targets in (svc.activation_targets(cid, WS, None), svc.knowledge_targets(cid, WS)):
        paths = {t["path"] for t in targets}
        assert plan not in paths and "Course/01 intro.pdf" in paths


def test_a_file_the_person_routes_to_personal_stays_out_even_when_sai_proposed_it(tmp_path: Path):
    svc, cid = build(tmp_path)
    svc.inventory(cid, WS)
    plan = "Evelyn_執行路線圖.html"
    svc.confirm(cid, WS, {plan: "personal"}, PersonalContextStore(persist=False))
    assert plan not in {t["path"] for t in svc.activation_targets(cid, WS, None)}


def test_zip_is_expanded_and_unsafe_members_dropped(tmp_path: Path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pack/Books/故事精華.html", FILES["drop/Books/故事精華.html"])
        z.writestr("pack/Course/01 intro.pdf", FILES["drop/Course/01 intro.pdf"])
        z.writestr("../evil.txt", b"escape")
        z.writestr("__MACOSX/pack/._x", b"junk")
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS)["id"]
    assert svc.add_file(cid, WS, "pack.zip", feed(buf.getvalue()))["files"] == 2
    view = svc.inventory(cid, WS)
    assert sorted(by_path(view)) == ["Books/故事精華.html", "Course/01 intro.pdf"]
    assert view["summary"]["readable"] == 2


@pytest.mark.parametrize(
    "raw", ["../x.html", "/etc/passwd", "C:/Users/x.html", "a/../../b.md", "a\x00b.md", "", "a/ ../b.md", "a/.. /b.md"]
)
def test_paths_that_could_escape_are_refused(raw: str):
    with pytest.raises(CollectionError):
        clean_path(raw)


def test_another_workspace_sees_no_collection(tmp_path: Path):
    svc, cid = build(tmp_path, {"a.md": b"# A\n\ntext"})
    with pytest.raises(CollectionError) as err:
        svc.get(cid, "workspace.other")
    assert err.value.code == "collection_not_found"


def _concept(name: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=name,
                              payload={"canonical_name": name}, provenance={"origin": "SOURCE_GROUNDED"})


def test_domain_formation_counts_one_document_once():
    from sai.cognition.candidates import KnowledgeCandidateStore

    signals, domains = DomainSignalStore(persist=False), DomainCandidateStore(persist=False)
    formation = DomainFormationService(workspace_id=WS, personal_context=PersonalContextStore(persist=False),
                                       domain_signals=signals, domain_candidates=domains,
                                       knowledge_candidates=KnowledgeCandidateStore(persist=False), enabled=True)
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_concept("AI 影片")])
    for n in range(19):
        formation.evaluate_source_growth(outcome, source_ref="source.ingest.col_x-0001", run_id=f"r{n}")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "AI 影片"}])).formed == []
    assert domains.list_active(workspace_id=WS) == []
    formation.evaluate_source_growth(outcome, source_ref="source.ingest.col_x-0002", run_id="r99")
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "AI 影片"}])).formed
    assert len(domains.list_active(workspace_id=WS)) == 1


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, base
    httpd.shutdown()


def put(base: str, cid: str, path: str, data: bytes) -> tuple[int, dict]:
    return http("POST", f"{base}/v1/attachments", data, {
        "Content-Type": "application/octet-stream", "X-Sai-Collection": cid,
        "X-Sai-Path": urllib.parse.quote(path)})


def post(base: str, path: str, body: dict) -> tuple[int, dict]:
    return http("POST", f"{base}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})


def test_http_flow_inventory_then_activate_per_folder(server):
    core, base = server
    status, body = post(base, "/v1/collections", {"name": "drop"})
    cid = body["collection"]["id"]
    assert status == 201
    for path, data in FILES.items():
        status, body = put(base, cid, path, data)
        assert status == 201, body
    assert put(base, cid, "../escape.md", b"x")[1]["error"] == "invalid_path"

    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200 and body["collection"]["summary"]["readable"] == 6
    assert post(base, f"/v1/collections/{cid}/activate", {})[1]["error"] == "triage_not_confirmed"

    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {}})[0] == 200
    status, body = post(base, f"/v1/collections/{cid}/activate", {"folder": "Course"})
    assert status == 200 and len(body["activated"]) == 2 and body["failed"] == []
    status, body = post(base, f"/v1/collections/{cid}/activate", {})
    assert status == 200 and len(body["activated"]) == 4
    assert body["collection"]["summary"]["activated"] == 6
    status, body = http("GET", f"{base}/v1/collections/{cid}")
    assert status == 200 and body["collection"]["status"] == "CONFIRMED"
    assert str(core.collections.root) not in json.dumps(body)


def test_release_shelves_knowledge_and_personal_files(server):
    core, base = server
    status, body = post(base, "/v1/collections", {"name": "oneflow"})
    cid = body["collection"]["id"]
    assert status == 201
    files = {
        "定價.html": page("定價筆記", "定價的三個原則寫給後來的人。根據資料 QUARTZPRICE7741。"),
        "方法.txt": "這是一份方法說明，講步驟與例子。\n".encode(),
        "執行計畫.html": page("執行計畫", "六個階段的安排。"),
        "掃描.pdf": scanned_pdf(),
    }
    for path, data in files.items():
        status, body = put(base, cid, path, data)
        assert status == 201, body

    status, body = post(base, f"/v1/collections/{cid}/release", {})
    assert status == 200, body
    items = by_path(body["collection"])
    assert items["定價.html"]["activated"] is True
    assert items["方法.txt"]["activated"] is True
    assert items["執行計畫.html"]["route"] == "personal" and items["執行計畫.html"]["activated"] is True
    assert body["collection"]["status"] == "INVENTORIED"
    assert body["collection"]["summary"]["problems"] == [{"path": "掃描.pdf", "reason": "pdf_no_text_layer"}]
    assert post(base, f"/v1/collections/{cid}/activate", {})[1]["error"] == "triage_not_confirmed"

    status, listed = http("GET", f"{base}/v1/library/sources")
    assert status == 200
    titles = {row["title"] for row in listed["sources"]}
    assert "定價筆記" in titles and "方法" in titles and "執行計畫" in titles

    token = "QUARTZPRICE7741"
    question = f"根據資料 {token}"
    status, found = http("GET", f"{base}/v1/knowledge/search?q={urllib.parse.quote(question)}")
    assert status == 200
    hit = next(item for item in found["items"] if token in item["excerpt"])
    from sai.runtime.schema import SaiRequest

    before = core.handle(SaiRequest(input=question))
    assert any(row.get("source_id") == hit["source_id"] for row in before.run.knowledge_used)
    assert token in json.dumps(before.run.citation_catalog, ensure_ascii=False)

    status, body = post(base, f"/v1/collections/{cid}/confirm", {"routes": {"定價.html": "personal"}})
    assert status == 200
    moved = by_path(body["collection"])["定價.html"]
    assert moved["route"] == "personal" and not moved.get("activated")
    status, listed = http("GET", f"{base}/v1/library/sources")
    assert status == 200
    titles = {row["title"] for row in listed["sources"]}
    assert "定價筆記" not in titles and "方法" in titles

    status, found = http("GET", f"{base}/v1/knowledge/search?q={urllib.parse.quote(token)}")
    assert status == 200 and all(token not in item["excerpt"] and token not in item["title"] for item in found["items"])
    after = core.handle(SaiRequest(input=question))
    assert all(row.get("source_id") != hit["source_id"] for row in after.run.knowledge_used)
    cites = json.dumps(after.run.citation_catalog, ensure_ascii=False)
    assert hit["source_id"] not in cites and token not in cites
    assert "定價的三個原則寫給後來的人" not in after.text
    live = list(core.knowledge.root.rglob("*.segments.jsonl"))
    assert live and all(token not in path.read_text(encoding="utf-8") for path in live)
    parked = list(core.knowledge.root.rglob("*.segments.jsonl.archived"))
    assert any(token in path.read_text(encoding="utf-8") for path in parked)


def test_release_shelves_all_twenty_files_personal_ones_too(server):
    _core, base = server
    _status, body = post(base, "/v1/collections", {"name": "twenty"})
    cid = body["collection"]["id"]
    for n in range(18):
        status, body = put(base, cid, f"docs/n{n:02d}.txt", f"文件 {n} 的正文，給後來的人看。\n".encode())
        assert status == 201, body
    for path, text in (("執行計畫.txt", "六個階段。\n"), ("我的目標.txt", "今年要完成的事。\n")):
        status, body = put(base, cid, path, text.encode())
        assert status == 201, body
    status, body = post(base, f"/v1/collections/{cid}/release", {})
    assert status == 200, body
    items = by_path(body["collection"])
    assert sum(1 for i in items.values() if i.get("activated")) == 20
    assert items["執行計畫.txt"]["route"] == "personal" and items["執行計畫.txt"]["activated"] is True
    assert items["我的目標.txt"]["route"] == "personal" and items["我的目標.txt"]["activated"] is True
    status, listed = http("GET", f"{base}/v1/library/sources")
    assert status == 200 and listed["count"] >= 20


def test_the_original_is_found_when_the_inventory_strips_a_shared_folder(tmp_path: Path):
    body = "<html><head><title>行銷筆記</title></head><body><p>對照組。</p></body></html>".encode()
    svc, cid = build(tmp_path, {"筆記/memo.html": body, "筆記/note.txt": "定價筆記\n\n看價值。".encode()})
    item = by_path(svc.inventory(cid, WS))["memo.html"]
    assert item["original_path"] == "筆記/memo.html"
    found = svc.original(WS, f"collection:{cid}/memo.html")
    assert found is not None and found[0].read_bytes() == body and found[1] == "memo.html"
    assert svc.original("workspace.other", f"collection:{cid}/memo.html") is None
    assert svc.original(WS, f"collection:{cid}/missing.html") is None
    assert svc.original(WS, "https://example.com/a") is None


def test_a_deleted_collection_keeps_no_parsed_state(tmp_path: Path):
    svc, cid = build(tmp_path, {"memo.txt": b"memo"})
    assert svc.original(WS, f"collection:{cid}/memo.txt") is not None
    assert cid in svc._parsed
    svc._state_path(cid).unlink()
    assert svc.original(WS, f"collection:{cid}/memo.txt") is None
    assert cid not in svc._parsed


def test_save_retries_when_the_state_file_is_briefly_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create("ws", "locked")["id"]
    real = os.replace
    refused: list[str | Path] = []

    def replace(src, dst):
        if len(refused) < 2 and Path(dst).name == f"{cid}.json":
            refused.append(dst)
            raise PermissionError(5, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr("sai.attachments.store.time.sleep", lambda _s: None)
    svc.add_file(cid, "ws", "a/one.html", feed(page("One", "body")))
    monkeypatch.setattr(os, "replace", real)

    assert len(refused) == 2
    assert not list((tmp_path / "col").rglob("*.tmp"))
    assert CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging").inventory(cid, "ws")["items"]


def _tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("place", ["beside it", "outside", "gone"])
def test_a_staging_folder_that_is_a_link_is_staged_again_and_what_it_points_to_is_kept(tmp_path: Path, place: str):
    svc, cid = build(tmp_path, {"drop/a.md": b"# A\n\nfirst text", "drop/b.md": b"# B\n\nsecond text"})
    target = tmp_path / "elsewhere" if place == "outside" else svc.staging_root / "another-folder"
    (target / "deep").mkdir(parents=True)
    (target / "manifest.json").write_text('{"mine": true}', encoding="utf-8")
    (target / "deep" / "note.txt").write_text("mine", encoding="utf-8")
    kept = _tree(target)
    link = svc.staging_root / f"{cid}-0000"
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    if place == "gone":
        target.rename(tmp_path / "moved")
        target = tmp_path / "moved"

    items = by_path(svc.inventory(cid, WS))

    assert {path: item["status"] for path, item in items.items()} == {"a.md": "STAGED", "b.md": "STAGED"}
    assert not is_link(link)
    assert "first text" in (link / "normalized.txt").read_text(encoding="utf-8")
    assert len(kept) == 2
    assert _tree(target) == kept


def test_a_save_that_was_killed_leaves_no_file_after_the_next_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class Killed(BaseException):
        pass

    def killed(_src, _dst):
        raise Killed

    svc, cid = build(tmp_path, {"a.md": b"# A"})
    other = svc.create(WS, "another import")["id"]
    for one in (cid, other):
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", killed)
            with pytest.raises(Killed):
                svc.add_file(one, WS, "b.xyz", feed(b"b"))
    state = svc.root / "state"
    assert len(list(state.glob("*.tmp"))) == 2

    svc.add_file(cid, WS, "c.xyz", feed(b"c"))

    assert [p.name.split(".")[0] for p in state.glob("*.tmp")] == [other], "only the leftovers of this collection go"
    assert svc.get(cid, WS)["file_count"] == 2


def test_a_collection_can_be_read_while_it_is_saved(tmp_path: Path):
    """On Windows a read is refused while the file is being replaced. On Linux this passes without a wait."""
    svc, cid = build(tmp_path, {f"{n}.xyz": b"x" for n in range(300)})
    state = svc._load(cid, WS)
    refused: list[CollectionError] = []
    reads: list[int] = []
    done = threading.Event()

    def read() -> None:
        while not done.is_set():
            try:
                reads.append(svc.get(cid, WS)["file_count"])
            except CollectionError as exc:
                refused.append(exc)
            time.sleep(0.0005)

    reader = threading.Thread(target=read)
    reader.start()
    try:
        for _ in range(200):
            with svc._lock:
                svc._save(state)
    finally:
        done.set()
        reader.join()
    assert set(reads) == {300}
    assert refused == []


def _held_for(patch: pytest.MonkeyPatch, path: Path, reads: float) -> None:
    """Another program refuses the next `reads` reads of this file."""
    real = Path.read_text
    refused: list[Path] = []

    def read_text(self: Path, *args, **kwargs) -> str:
        if self == path and len(refused) < reads:
            refused.append(self)
            raise PermissionError(13, "held by another program", str(self))
        return real(self, *args, **kwargs)

    patch.setattr(Path, "read_text", read_text)


def test_a_wait_for_a_held_collection_lets_an_upload_to_another_one_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    svc, held = build(tmp_path, {"a.xyz": b"a"})
    other = svc.create(WS, "another import")["id"]
    through: list[bool] = []

    def wait(_seconds: float) -> None:
        upload = threading.Thread(target=svc.add_file, args=(other, WS, f"{len(through)}.xyz", feed(b"b")), daemon=True)
        upload.start()
        upload.join(10)
        through.append(not upload.is_alive())

    with monkeypatch.context() as patch:
        _held_for(patch, svc._state_path(held), float("inf"))
        patch.setattr("time.sleep", wait)
        with pytest.raises(CollectionError, match="another program is using"):
            svc.add_file(held, WS, "b.xyz", feed(b"b"))

    assert through
    assert all(through), "the upload waited for the file of another import"
    assert svc.get(other, WS)["file_count"] == len(through)


def test_an_upload_and_a_split_are_saved_when_the_file_was_held_for_a_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    svc, cid = build(tmp_path, {"a.md": b"# A\n\nfirst text"})
    for change in (
        lambda: svc.add_file(cid, WS, "b.xyz", feed(b"b")),
        lambda: svc.inventory(cid, WS),
        lambda: svc.confirm(cid, WS, {}, PersonalContextStore(persist=False)),
    ):
        with monkeypatch.context() as patch:
            _held_for(patch, svc._state_path(cid), 3)
            change()
    view = svc.get(cid, WS)
    assert (view["file_count"], view["status"]) == (2, "CONFIRMED")


def test_a_hundred_reads_of_a_held_collection_do_not_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    svc, cid = build(tmp_path, {"a.xyz": b"a"})
    waits: list[float] = []
    with monkeypatch.context() as patch:
        _held_for(patch, svc._state_path(cid), float("inf"))
        patch.setattr("time.sleep", waits.append)
        for _ in range(100):
            with pytest.raises(CollectionError, match="another program is using"):
                svc.original(WS, f"collection:{cid}/a.xyz")
    assert waits == []


def test_a_library_import_is_active_on_arrival_personal_files_too(server):
    """SAI-678 (ADR-134 point 10): 檔案庫「匯入檔案」 creates a loose_is_new collection and inventories it.
    Every readable file is active when the inventory answers, one whose text looks broken too (ADR-138)."""
    _core, base = server
    status, body = post(base, "/v1/collections", {"name": "", "loose_is_new": True})
    cid = body["collection"]["id"]
    assert status == 201
    goal = "我今年想把英文練好。我每天早上讀一篇文章。我會記下我不懂的字。我週末複習。我希望年底能看懂原文書。\n"
    files = {
        "我的目標.txt": goal.encode(),
        "筆記.txt": "定價的三個原則寫給後來的人。\n".encode(),
        "亂碼.txt": ("\ufffd" * 40 + "abc\n").encode(),
    }
    for path, data in files.items():
        status, body = put(base, cid, path, data)
        assert status == 201, body
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200, body
    items = by_path(body["collection"])
    assert items["我的目標.txt"]["route"] == "personal" and items["我的目標.txt"]["activated"] is True
    assert items["筆記.txt"]["activated"] is True
    assert items["亂碼.txt"]["activated"] is True
    status, listed = http("GET", f"{base}/v1/library/sources")
    active = {row["id"]: row["active"] for row in listed["sources"]}
    assert active[f"source.ingest.{items['我的目標.txt']['run_id']}"] is True
    assert active[f"source.ingest.{items['筆記.txt']['run_id']}"] is True
    assert active[f"source.ingest.{items['亂碼.txt']['run_id']}"] is True


def test_a_collection_that_is_not_a_library_import_still_waits_for_release(server):
    _core, base = server
    status, body = post(base, "/v1/collections", {"name": "drop"})
    cid = body["collection"]["id"]
    put(base, cid, "筆記.txt", "定價的三個原則寫給後來的人。\n".encode())
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200 and not by_path(body["collection"])["筆記.txt"].get("activated")


def test_a_confirm_that_fails_part_way_creates_no_second_note_on_the_retry(tmp_path: Path, monkeypatch):
    svc, cid = build(tmp_path)
    svc.inventory(cid, WS)
    pc = PersonalContextStore(persist=False)
    real, calls = pc.create, []

    def second_fails(**kw):
        calls.append(kw["metadata"]["collection_path"])
        if len(calls) == 2:
            raise OSError("disk full")
        return real(**kw)

    monkeypatch.setattr(pc, "create", second_fails)
    with pytest.raises(OSError):
        svc.confirm(cid, WS, {}, pc)
    view = svc.confirm(cid, WS, {}, pc)
    made = pc.list_all(workspace_id=WS)
    assert sorted(i.metadata["collection_path"] for i in made) == sorted(view["summary"]["personal"])
    ids = {p: i["personal_context_id"] for p, i in by_path(view).items() if i.get("route") == "personal"}
    assert ids == {i.metadata["collection_path"]: i.id for i in made}
