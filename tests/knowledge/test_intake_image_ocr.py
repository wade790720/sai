"""Library images: their text, read by a vision route the person approved for the import, becomes a citable source.

The transcription is the source text (image_ocr, MODEL_DERIVED). The model's description is kept apart and never
staged as text (ADR-048). Every vision call here goes to a fake provider (tests/isolation.py).
"""

from __future__ import annotations

import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from sai.attachments.extract import FAILED, READY, Snapshot
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.ingestion.models import IngestionRequest, IngestionSourceType
from sai.knowledge.ingestion.pipeline import IngestionError, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from tests.isolation import FakeVision, use_vision
from tests.knowledge.test_intake_collection import WS, by_path, feed, page, post, put
from tests.test_runtime_chat_003a import http

SCOPE = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
TEXT = "營養標示：每份熱量 210 大卡，蛋白質 12 公克。"
SEEN = {"image_kind": "document", "visible_text": TEXT, "description": "一張白底的營養標示圖。", "uncertain": ""}


@pytest.fixture()
def served(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, base
    httpd.shutdown()


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (240, 120), (250, 250, 250)).save(buf, "PNG")
    return buf.getvalue()


def snap(text: str = TEXT, status: str = READY, code: str | None = None) -> Snapshot:
    return Snapshot(
        blob_sha="x",
        version="v",
        kind="png",
        method="vision",
        status=status,
        failure_code=code,
        text=text,
        description="一張白底的營養標示圖。",
        vision={
            "provider": "fakevis",
            "model": "see-1",
            "egress_host": "fakevis.vision.example",
            "prompt_version": "003c.1",
            "usage": {"total_tokens": 50},
            "uncertain": "",
            "attempts": [{"egress_host": "fakevis.vision.example", "sent": True, "latency_ms": 12}],
        },
    )


def ingest(tmp_path: Path, ocr=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    blob = tmp_path / "label.png"
    blob.write_bytes(png())
    request = IngestionRequest(
        source_path=str(blob),
        requested_destination_scope=SCOPE,
        run_id="img-1",
        source_type=IngestionSourceType.IMAGE,
        title="label",
    )
    return run_ingestion(request, staging_root=tmp_path / "staging", ocr=ocr)


def test_the_transcription_is_the_source_and_the_route_is_recorded(tmp_path: Path) -> None:
    run = ingest(tmp_path, ocr=lambda _path: snap())
    art = Path(run.artifact_dir)
    text = (art / "normalized.txt").read_text(encoding="utf-8").strip()
    assert text == TEXT and "白底" not in text
    manifest = json.loads((art / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["extractor"] == {
        "status": "ocr",
        "provider": "fakevis",
        "model": "see-1",
        "prompt_schema_version": "003c.1",
    }
    staged = (art / "staged_bundle.yaml").read_text(encoding="utf-8")
    assert "image_ocr" in staged and "MODEL_DERIVED" in staged and "fakevis.vision.example" in staged


def test_an_image_is_not_staged_without_approval_text_or_a_reading(tmp_path: Path) -> None:
    cases = [
        (None, "vision_consent_required"),
        (lambda _p: snap(text=""), "image_no_text"),
        (lambda _p: snap(text="", status=FAILED, code="VISION_TIMEOUT"), "vision_timeout"),
    ]
    for n, (ocr, code) in enumerate(cases):
        try:
            ingest(tmp_path / str(n), ocr=ocr)
        except IngestionError as exc:
            assert exc.code == code
        else:
            raise AssertionError(f"staged without a reading: {code}")
        assert not (tmp_path / str(n) / "staging" / "img-1").exists()


def test_read_images_stages_only_images_no_page_uses(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    files = {"標示.png": png(), "頁.html": page("頁", "說明", ("fig.png",)), "fig.png": png()}
    for path, data in files.items():
        svc.add_file(cid, WS, path, feed(data))
    before = by_path(svc.inventory(cid, WS))
    assert before["標示.png"]["status"] in ("IMAGE", "UNSUPPORTED") and before["fig.png"]["status"] == "FIGURE"

    read: list[Path] = []

    def ocr(path: Path) -> Snapshot:
        read.append(path)
        return snap()

    after = by_path(svc.read_images(cid, WS, ocr))
    assert len(read) == 1
    item = after["標示.png"]
    assert item["status"] == "STAGED" and item["route"] == "knowledge" and "reason" not in item
    assert (tmp_path / "staging" / item["run_id"] / "normalized.txt").read_text(encoding="utf-8").strip() == TEXT
    assert after["fig.png"]["status"] == "FIGURE"
    assert svc.read_images(cid, WS, ocr)["summary"]["readable"] == 2
    assert len(read) == 1


def test_identical_images_are_read_once_and_a_failed_read_is_read_again(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    for path in ("a.png", "b.png"):
        svc.add_file(cid, WS, path, feed(png()))
    svc.inventory(cid, WS)
    replies = [snap(text="", status=FAILED, code="VISION_TIMEOUT"), snap()]
    read: list[Path] = []

    def ocr(path: Path) -> Snapshot:
        read.append(path)
        return replies[len(read) - 1]

    failed = by_path(svc.read_images(cid, WS, ocr))
    assert len(read) == 1 and {i["reason"] for i in failed.values()} == {"vision_timeout"}
    after = by_path(svc.read_images(cid, WS, ocr))
    assert len(read) == 2 and {i["status"] for i in after.values()} == {"STAGED"}


def test_an_image_without_text_is_not_sent_again(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "blank.png", feed(png()))
    svc.inventory(cid, WS)
    read: list[Path] = []

    def ocr(path: Path) -> Snapshot:
        read.append(path)
        return snap(text="")

    assert by_path(svc.read_images(cid, WS, ocr))["blank.png"]["reason"] == "image_no_text"
    svc.read_images(cid, WS, ocr)
    assert len(read) == 1


def test_an_image_confirmed_as_personal_during_its_reading_stays_out_of_knowledge(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "label.png", feed(png()))
    svc.inventory(cid, WS)
    made: list[dict] = []

    class Personal:
        def create(self, **kw):
            made.append(kw)
            return SimpleNamespace(id=f"pc-{len(made)}")

    def ocr(_path: Path) -> Snapshot:
        other = threading.Thread(target=lambda: svc.confirm(cid, WS, {"label.png": "personal"}, Personal()))
        other.start()
        other.join(timeout=10)
        return snap()

    item = by_path(svc.read_images(cid, WS, ocr))["label.png"]
    assert len(made) == 1 and item["personal_context_id"] == "pc-1"
    assert item["status"] == "IMAGE" and item["route"] == "personal"
    assert svc.activation_targets(cid, WS, None) == []


def test_other_collections_are_not_held_while_an_image_is_read(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "a.png", feed(png()))
    svc.inventory(cid, WS)
    created: list[str] = []

    def ocr(_path: Path) -> Snapshot:
        other = threading.Thread(target=lambda: created.append(svc.create(WS, "")["id"]))
        other.start()
        other.join(timeout=10)
        return snap()

    svc.read_images(cid, WS, ocr)
    assert len(created) == 1, "creating another collection waited for the vision call"


def test_http_reads_only_through_a_route_the_person_ticked(served) -> None:
    core, base = served
    fake = FakeVision(reply=SEEN)
    use_vision(core, fake)
    cid = post(base, "/v1/collections", {"name": ""})[1]["collection"]["id"]
    assert put(base, cid, "標示.png", png())[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    routes = body["collection"]["vision_routes"]
    assert status == 200 and routes == [
        {"provider": "fakevis", "model": "see-1", "egress_host": "fakevis.vision.example"}
    ]

    for consent in (None, [], [{**routes[0], "egress_host": "elsewhere.example"}]):
        status, body = post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": consent})
        assert (status, body["error"]) == (409, "vision_consent_required")
    assert fake.calls == []

    status, body = post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": routes})
    item = by_path(body["collection"])["標示.png"]
    assert status == 200 and item["status"] == "STAGED" and len(fake.calls) == 1
    source_id = f"source.ingest.{item['run_id']}"
    status, page_ = http("GET", f"{base}/v1/library/sources/{source_id}")
    assert status == 200, page_
    ocr = page_["source"]["ocr"]
    assert ocr["text"] == TEXT and ocr["provider"] == "fakevis" and ocr["description"] == SEEN["description"]

    use_vision(core, FakeVision(configured=False))
    status, body = post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": routes})
    assert (status, body["error"]) == (409, "vision_provider_unavailable")


def test_confirm_waits_for_a_reading_of_the_same_collection(served) -> None:
    core, base = served
    cid = post(base, "/v1/collections", {"name": ""})[1]["collection"]["id"]
    put(base, cid, "label.png", png())
    post(base, f"/v1/collections/{cid}/inventory", {})
    done: list[int] = []
    with core.collections.release_lock(cid):
        other = threading.Thread(
            target=lambda: done.append(post(base, f"/v1/collections/{cid}/confirm", {"routes": {}})[0])
        )
        other.start()
        other.join(timeout=0.5)
        assert done == [], "confirm ran while read-images held the collection"
    other.join(timeout=10)
    assert done == [200]


def test_an_activated_image_source_is_cited_in_chat(served) -> None:
    from sai.runtime.schema import SaiRequest

    core, base = served
    token = "營養標示 QUARTZLABEL5521"
    use_vision(core, FakeVision(reply={**SEEN, "visible_text": f"{token}：每份熱量 210 大卡。"}))
    cid = post(base, "/v1/collections", {"name": ""})[1]["collection"]["id"]
    put(base, cid, "label.png", png())
    routes = post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"]["vision_routes"]
    run_id = by_path(post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": routes})[1]["collection"])[
        "label.png"
    ]["run_id"]
    status, body = post(base, f"/v1/knowledge/{run_id}/activate", {})
    assert status == 200, body
    resp = core.handle(SaiRequest(input=f"{token} 每份熱量多少？"))
    assert any(row.get("source_id") == f"source.ingest.{run_id}" for row in resp.run.knowledge_used)
    assert token in json.dumps(resp.run.citation_catalog, ensure_ascii=False)
    cited = next(e for e in resp.run.citation_catalog if e.get("source_id") == f"source.ingest.{run_id}")
    assert (cited["authority"], cited["source_label"]) == ("MODEL_DERIVED", "模型轉錄")
