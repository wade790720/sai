from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from sai.attachments.extract import FAILED, READY, Snapshot, run_pdf_worker
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.ingestion.models import IngestionRequest, IngestionSourceType
from sai.knowledge.ingestion.pipeline import IngestionError, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from tests.isolation import FakeVision, use_vision
from tests.knowledge.test_intake_collection import WS, by_path, feed, post, put
from tests.knowledge.test_intake_image_ocr import png
from tests.test_runtime_chat_003a import http

SCOPE = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
PAGE_TEXT = {"0001.png": "第一頁：專案背景。", "0003.png": "第三頁：建議增設 260 個停車柱。"}


def scanned(pages: int = 3) -> bytes:
    images = [Image.new("RGB", (600, 800), (250, 250, 250 - 20 * n)) for n in range(pages)]
    buf = io.BytesIO()
    images[0].save(buf, "PDF", save_all=True, append_images=images[1:])
    return buf.getvalue()


def snap(path: Path) -> Snapshot:
    text = PAGE_TEXT.get(path.name, "")
    return Snapshot(
        blob_sha="x",
        version="v",
        kind="png",
        method="vision",
        status=READY,
        text=text,
        description="掃描頁。",
        vision={
            "provider": "fakevis",
            "model": "see-1",
            "egress_host": "fakevis.vision.example",
            "prompt_version": "003c.1",
            "usage": {"total_tokens": 40},
            "uncertain": "",
            "attempts": [{"egress_host": "fakevis.vision.example", "sent": True, "latency_ms": 9}],
        },
    )


@pytest.fixture()
def served(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, base
    httpd.shutdown()


def test_the_worker_renders_every_page_to_a_png(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(scanned())
    result, isolation = run_pdf_worker(pdf, render=(tmp_path, 400))
    assert result == {"ok": True, "page_count": 3, "pages": ["0001.png", "0002.png", "0003.png"]}
    assert isolation["process"] is True
    with Image.open(tmp_path / "0002.png") as page:
        assert max(page.size) == 400


def test_each_page_keeps_its_number(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(scanned())
    read: list[str] = []

    def ocr(path: Path) -> Snapshot:
        read.append(path.name)
        return snap(path)

    request = IngestionRequest(
        source_path=str(pdf),
        requested_destination_scope=SCOPE,
        run_id="scan-1",
        source_type=IngestionSourceType.PDF,
        title="scan",
    )
    run = run_ingestion(request, staging_root=tmp_path / "staging", ocr=ocr)
    assert read == ["0001.png", "0002.png", "0003.png"]
    art = Path(str(run.artifact_dir))
    segments = [json.loads(line) for line in (art / "segments.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(s["page"], s["text"]) for s in segments] == [(1, PAGE_TEXT["0001.png"]), (3, PAGE_TEXT["0003.png"])]
    assert run.warnings == ["scanned PDF pages without text: [2]"]
    assert run.extractor.status == "ocr" and run.extractor.model == "see-1"
    staged = (art / "staged_bundle.yaml").read_text(encoding="utf-8")
    assert "image_ocr" in staged and "掃描頁" not in (art / "normalized.txt").read_text(encoding="utf-8")
    assert "transcript_authority: MODEL_DERIVED" in staged


def test_a_scan_with_no_text_on_any_page_is_not_staged(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(scanned(2))
    request = IngestionRequest(
        source_path=str(pdf),
        requested_destination_scope=SCOPE,
        run_id="scan-2",
        source_type=IngestionSourceType.PDF,
        title="scan",
    )
    for n, (ocr, code) in enumerate(
        [
            (None, "pdf_no_text_layer"),
            (
                lambda p: Snapshot(
                    blob_sha="x", version="v", kind="png", method="vision", status=FAILED, failure_code="VISION_TIMEOUT"
                ),
                "vision_timeout",
            ),
        ]
    ):
        with pytest.raises(IngestionError) as info:
            run_ingestion(request, staging_root=tmp_path / str(n), ocr=ocr)
        assert info.value.code == code


def test_a_page_that_was_not_read_keeps_the_whole_scan_out(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(scanned())
    request = IngestionRequest(
        source_path=str(pdf),
        requested_destination_scope=SCOPE,
        run_id="scan-3",
        source_type=IngestionSourceType.PDF,
        title="scan",
    )
    timeout = Snapshot(
        blob_sha="x", version="v", kind="png", method="vision", status=FAILED, failure_code="VISION_TIMEOUT"
    )
    cut = Snapshot(
        blob_sha="x", version="v", kind="png", method="vision", status=FAILED, failure_code="VISION_OUTPUT_TRUNCATED"
    )

    def reader(page_two: Snapshot, read: list[str]):
        def ocr(path: Path) -> Snapshot:
            read.append(path.name)
            return page_two if path.name == "0002.png" else snap(path)

        return ocr

    for n, (page_two, code) in enumerate([(timeout, "vision_timeout"), (cut, "vision_output_truncated")]):
        read: list[str] = []
        with pytest.raises(IngestionError) as info:
            run_ingestion(request, staging_root=tmp_path / str(n), ocr=reader(page_two, read))
        assert info.value.code == code and read == ["0001.png", "0002.png"]
        assert not (tmp_path / str(n) / "scan-3").exists()


class CutVision(FakeVision):
    """Its answers stop at the output cap inside the visible text, as a real cut reply does."""

    def generate(self, prompt: str, **kwargs):
        res = super().generate(prompt, **kwargs)
        res.text = res.text[: res.text.index("visible_text") + 20]
        res.finish_reason, res.truncated = "length", True
        return res


def test_a_cut_reading_is_a_failed_attempt_whose_tokens_are_counted(tmp_path: Path) -> None:
    from tests.isolation import isolated_core

    vision = isolated_core(tmp_path, vision=CutVision()).attachments.vision
    image = tmp_path / "標示.png"
    image.write_bytes(png())
    read = vision.reader(vision.eligible())(image)
    assert read.failure_code == "VISION_OUTPUT_TRUNCATED"
    assert [(a["outcome"], a["error_code"]) for a in read.vision["attempts"]] == [("FAILED", "TRUNCATED")]
    assert read.vision["usage"] == {"total_tokens": 50}


def test_a_reading_cut_by_the_output_cap_is_final(served) -> None:
    core, base = served
    fake = CutVision()
    use_vision(core, fake)
    cid = post(base, "/v1/collections", {"name": ""})[1]["collection"]["id"]
    put(base, cid, "報告.pdf", scanned())
    put(base, cid, "標示.png", png())
    routes = post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"]["vision_routes"]
    for _ in range(2):
        items = by_path(post(base, f"/v1/collections/{cid}/read-images", {"vision_consent": routes})[1]["collection"])
        assert [(items[p]["status"], items[p]["reason"]) for p in ("報告.pdf", "標示.png")] == [
            ("UNREADABLE", "vision_output_truncated")
        ] * 2
        assert len(fake.calls) == 2, "a cut page or image was sent again"
    assert {c["max_tokens"] for c in fake.calls} == {4096}


def test_read_images_reads_a_scanned_pdf_and_the_source_page_shows_its_pages(served) -> None:
    core, base = served
    fake = FakeVision(
        reply={
            "image_kind": "document",
            "visible_text": "掃描頁上的字 PAGEWORD",
            "description": "頁面",
            "uncertain": "",
        }
    )
    use_vision(core, fake)
    cid = post(base, "/v1/collections", {"name": ""})[1]["collection"]["id"]
    assert put(base, cid, "報告.pdf", scanned())[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert by_path(body["collection"])["報告.pdf"]["reason"] == "pdf_no_text_layer" and fake.calls == []
    status, body = post(
        base, f"/v1/collections/{cid}/read-images", {"vision_consent": body["collection"]["vision_routes"]}
    )
    item = by_path(body["collection"])["報告.pdf"]
    assert status == 200 and item["status"] == "STAGED" and len(fake.calls) == 3
    page = http("GET", f"{base}/v1/library/sources/source.ingest.{item['run_id']}")[1]["source"]
    assert [(p["page"], p["text"]) for p in page["ocr"]["pages"]] == [(n, "掃描頁上的字 PAGEWORD") for n in (1, 2, 3)]


def test_the_original_text_of_a_scan_names_its_pages_without_text(served) -> None:
    core, base = served
    cid = core.collections.create(core.workspace_id, "")["id"]
    core.collections.add_file(cid, core.workspace_id, "scan.pdf", feed(scanned()))
    core.collections.inventory(cid, core.workspace_id)
    item = by_path(core.collections.read_images(cid, core.workspace_id, snap))["scan.pdf"]
    sid = f"source.ingest.{item['run_id']}"
    assert http("GET", f"{base}/v1/library/sources/{sid}/text")[1]["pages_without_text"] == [2]


def test_collection_service_retries_a_scan_whose_reading_failed(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "scan.pdf", feed(scanned(1)))
    svc.inventory(cid, WS)
    failed = Snapshot(
        blob_sha="x", version="v", kind="png", method="vision", status=FAILED, failure_code="VISION_TIMEOUT"
    )
    assert by_path(svc.read_images(cid, WS, lambda p: failed))["scan.pdf"]["reason"] == "vision_timeout"
    assert by_path(svc.read_images(cid, WS, lambda p: snap(p)))["scan.pdf"]["status"] == "STAGED"


def test_a_scan_with_no_text_is_not_sent_again(tmp_path: Path) -> None:
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "blank.pdf", feed(scanned(2)))
    svc.inventory(cid, WS)
    read: list[str] = []

    def ocr(path: Path) -> Snapshot:
        read.append(path.name)
        return snap(path.with_name("0002.png"))

    assert by_path(svc.read_images(cid, WS, ocr))["blank.pdf"]["reason"] == "image_no_text"
    svc.read_images(cid, WS, ocr)
    assert read == ["0001.png", "0002.png"]


def test_a_text_pdf_whose_read_timed_out_is_not_read_as_images(tmp_path: Path, monkeypatch) -> None:
    reads: list[str] = []

    def timed_out(path, sha):
        reads.append(path.name)
        return Snapshot(blob_sha=sha, version="v", kind="pdf", method="pdf", status=FAILED, failure_code="PDF_TIMEOUT")

    monkeypatch.setattr("sai.attachments.extract.extract_pdf", timed_out)
    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "report.pdf", feed(scanned(1)))
    svc.inventory(cid, WS)
    item = by_path(svc.read_images(cid, WS, snap))["report.pdf"]
    assert (item["status"], item["reason"]) == ("UNREADABLE", "pdf_timeout")
    assert len(reads) == 1, "read-images read a text PDF again"


def test_a_scan_whose_page_render_timed_out_is_read_again(tmp_path: Path, monkeypatch) -> None:
    from sai.attachments import extract

    real = extract.run_pdf_worker

    def render_times_out(path, limits=extract.LIMITS, render=None):
        return ({"ok": False, "code": "PDF_TIMEOUT"}, {}) if render else real(path, limits)

    svc = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    cid = svc.create(WS, "")["id"]
    svc.add_file(cid, WS, "scan.pdf", feed(scanned(1)))
    svc.inventory(cid, WS)
    with monkeypatch.context() as m:
        m.setattr(extract, "run_pdf_worker", render_times_out)
        assert by_path(svc.read_images(cid, WS, snap))["scan.pdf"]["reason"] == "pdf_render_timeout"
    assert by_path(svc.read_images(cid, WS, snap))["scan.pdf"]["status"] == "STAGED"
