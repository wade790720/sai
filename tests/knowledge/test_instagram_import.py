"""Instagram export import: parser, collection path, HTTP header. Synthetic fixtures only."""

from __future__ import annotations

import io
import json
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from sai.knowledge.ingestion import instagram
from sai.knowledge.ingestion.collection import CollectionError, CollectionService
from sai.runtime.personal_context import PersonalContextStore
from tests.test_runtime_chat_003a import http

WS = "workspace.local-default"
FIXTURE = Path(__file__).parents[1] / "fixtures" / "instagram_export"


def make_zip(only: tuple[str, ...] = (), extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(FIXTURE.rglob("*")):
            rel = f.relative_to(FIXTURE).as_posix()
            if f.is_file() and (not only or any(rel.endswith(o) for o in only)):
                z.writestr(rel, f.read_bytes())
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def feed(data: bytes):
    def stream(sink):
        for i in range(0, len(data), 4096):
            sink(data[i:i + 4096])
        return len(data)
    return stream


def parse(data: bytes) -> list[dict]:
    return instagram.parse_export(io.BytesIO(data))


def test_json_export_posts_time_link_and_mojibake():
    posts = parse(make_zip(only=("posts_1.json", "archived_posts.json")))
    texts = [p["text"] for p in posts]
    assert len(posts) == 4  # the caption-less post and other.json are dropped
    assert "我今年的目標是每週寫一篇筆記，慢慢整理自己的想法。 Café notes ☕" in texts
    assert not any("Ã" in t for t in texts)
    trip = next(p for p in posts if "lake" in p["text"])  # multi-photo caption lives on the post
    assert trip["time"] == "2024-05-07 16:40 UTC" and trip["link"] == "media/posts/202405/b1.jpg"
    assert posts[0]["time"].startswith("2023-01")  # oldest first


def test_html_export_caption_and_date():
    posts = parse(make_zip(only=("posts_1.html",)))
    assert posts == [{"text": "HTML variant caption & synthetic", "time": "2024-07-04 09:30",
                      "link": "media/posts/202407/h1.jpg", "origin": "content/posts_1.html"}]


def test_fix_mojibake_leaves_correct_text_alone():
    assert instagram.fix_mojibake("CafÃ©") == "Café"
    assert instagram.fix_mojibake("Café") == "Café"  # a lone é is not valid UTF-8 as latin-1 bytes
    assert instagram.fix_mojibake("日本語") == "日本語"


@pytest.mark.parametrize("data,code", [
    (b"not a zip at all", "archive_invalid"),
    (make_zip(extra={"unrelated/readme.txt": b"hello"}, only=("nothing-matches",)), "not_instagram_export"),
    (make_zip(only=("nothing-matches",), extra={"your_instagram_activity/media/posts_1.json": b"{broken"}), "instagram_json_invalid"),
    (make_zip(only=("nothing-matches",), extra={"your_instagram_activity/media/posts_1.json": b"\xff\xfe"}), "instagram_json_invalid"),
    (make_zip(only=("nothing-matches",), extra={"your_instagram_activity/media/posts_1.json": b'"a string"'}), "instagram_json_invalid"),
], ids=["not-zip", "no-instagram-files", "broken-json", "not-utf8", "json-not-list"])
def test_bad_archives_give_a_clear_code(data, code):
    with pytest.raises(instagram.InstagramImportError) as err:
        parse(data)
    assert err.value.code == code and err.value.message


def test_member_over_the_cap_is_refused_without_trusting_the_header(monkeypatch):
    monkeypatch.setattr(instagram, "MEMBER_BYTES", 100)
    big = json.dumps([{"title": "x" * 500, "creation_timestamp": 1}]).encode()
    with pytest.raises(instagram.InstagramImportError) as err:
        parse(make_zip(only=("nothing-matches",), extra={"content/posts_1.json": big}))
    assert err.value.code == "archive_too_large"


def test_traversal_names_are_never_matched_or_written(tmp_path: Path):
    data = make_zip(only=("posts_1.json",), extra={"../../evil/posts_2.json": b"[]", "/abs/content/posts_3.json": b"[]"})
    assert len(parse(data)) == 3
    assert not (tmp_path.parent / "evil").exists()


def test_import_stages_documents_and_confirm_keeps_provenance(tmp_path: Path):
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "ig")["id"]
    receipt = svc.add_file(cid, WS, "instagram.zip", feed(make_zip(only=("posts_1.json", "archived_posts.json"))), source="instagram")
    assert receipt["posts"] == 4 and receipt["files"] == 3  # 2023-01, 2024-05, 2024-06
    view = svc.inventory(cid, WS)
    assert view["status"] == "INVENTORIED" and view["summary"]["readable"] == 3
    assert all(i["status"] == "STAGED" for i in view["items"])
    assert not any(i.get("activated") for i in view["items"])  # staging only
    assert all(i["route_proposed"] == i["route"] == "personal" and "instagram_export" in i["signals"]
               for i in view["items"])
    assert svc.knowledge_targets(cid, WS) == []  # /release has nothing to activate
    march = next(i for i in view["items"] if "2024-05" in i["path"])
    text = (tmp_path / "staging" / march["run_id"] / "normalized.txt").read_text(encoding="utf-8")
    assert "來源：Instagram 匯出檔 your_instagram_activity/media/posts_1.json" in text and "2024-05-07" in text

    pc = PersonalContextStore(persist=False)
    svc.confirm(cid, WS, {}, pc)  # the Owner changes nothing: every month is already a candidate
    made = pc.list_active(workspace_id=WS)
    assert len(made) == 3 and {m.lifecycle for m in made} == {"CANDIDATE"} and {m.provenance for m in made} == {"imported"}
    assert march["path"] in {m.metadata["collection_path"] for m in made}
    assert not any(zipfile.is_zipfile(f) for f in svc.blobs.root.glob("blobs/*/*"))  # the export zip is not kept


def test_hostile_members_are_refused_cheaply(monkeypatch):
    many = b"[" + b",".join([b"{}"] * (instagram.MAX_POSTS + 1)) + b"]"
    with pytest.raises(instagram.InstagramImportError) as err:
        parse(make_zip(only=("nothing-matches",), extra={"content/posts_1.json": many}))
    assert err.value.code == "instagram_too_many_posts"
    html = b"<html>" + b"<x>" * (instagram.HTML_BYTES // 3 + 1)
    with pytest.raises(instagram.InstagramImportError) as err:
        parse(make_zip(only=("nothing-matches",), extra={"content/posts_1.html": html}))
    assert err.value.code == "archive_too_large"
    monkeypatch.setattr(instagram, "MAX_POSTS", 2)
    rows = b"".join(b"<h2>c</h2>" for _ in range(3))
    with pytest.raises(instagram.InstagramImportError) as err:
        parse(make_zip(only=("nothing-matches",), extra={"content/posts_1.html": rows}))
    assert err.value.code == "instagram_too_many_posts"


def test_origin_is_stripped_of_control_characters():
    name = "your_instagram_activity/media/posts_1.json"
    posts = parse(make_zip(only=("nothing-matches",), extra={name: b'[{"title":"hi","creation_timestamp":1}]'}))
    assert posts[0]["origin"] == name
    bad = "content/[31mposts_2.json"
    assert instagram._clean(bad) == "content/[31mposts_2.json"


def test_failed_import_keeps_no_blob(tmp_path: Path, monkeypatch):
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS)["id"]
    def blobs():
        return list(svc.blobs.root.glob("blobs/*/*"))

    with pytest.raises(CollectionError):
        svc.add_file(cid, WS, "a.zip", feed(make_zip(only=("other.json",))), source="instagram")
    assert blobs() == []
    from sai.knowledge.ingestion import collection as col
    monkeypatch.setattr(col, "FILE_BYTES", 1500)  # the 2023 month fits, a later one does not
    big = json.dumps([{"title": "a" * 1000, "creation_timestamp": 1_700_000_000},
                      {"title": "b" * 2000, "creation_timestamp": 1_720_000_000}]).encode()
    with pytest.raises(CollectionError) as err:
        svc.add_file(cid, WS, "a.zip", feed(make_zip(only=("nothing-matches",), extra={"content/posts_1.json": big})),
                     source="instagram")
    assert err.value.code == "file_too_large" and blobs() == [] and svc.get(cid, WS)["file_count"] == 0


def test_import_errors_leave_the_collection_open(tmp_path: Path):
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS)["id"]
    for name, data, code in [("a.zip", b"junk", "archive_invalid"), ("a.txt", b"x", "archive_invalid"),
                             ("a.zip", make_zip(only=("other.json",)), "not_instagram_export")]:
        with pytest.raises(CollectionError) as err:
            svc.add_file(cid, WS, name, feed(data), source="instagram")
        assert err.value.code == code
    with pytest.raises(CollectionError) as err:
        svc.add_file(cid, WS, "a.zip", feed(b"x"), source="tiktok")
    assert err.value.code == "source_unsupported"
    assert svc.get(cid, WS)["file_count"] == 0


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, base
    httpd.shutdown()


def test_http_upload_with_source_header(server):
    _core, base = server
    status, body = http("POST", f"{base}/v1/collections", json.dumps({"name": "ig"}).encode(), {"Content-Type": "application/json"})
    cid = body["collection"]["id"]

    def put(data: bytes):
        return http("POST", f"{base}/v1/attachments", data, {
            "Content-Type": "application/octet-stream", "X-Sai-Collection": cid,
            "X-Sai-Path": urllib.parse.quote("instagram.zip"), "X-Sai-Source": "instagram"})

    status, body = put(b"not a zip")
    assert status == 400 and body["error"] == "archive_invalid"
    status, body = put(make_zip(only=("posts_1.json",)))
    assert status == 201 and body["collection_file"]["posts"] == 3
    status, body = http("POST", f"{base}/v1/collections/{cid}/release", b"{}", {"Content-Type": "application/json"})
    assert status == 200 and body["collection"]["summary"]["readable"] == 2
    assert not any(i.get("activated") for i in body["collection"]["items"])
    assert all(i["route"] == "personal" for i in body["collection"]["items"])
