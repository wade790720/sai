"""RUNTIME-CHAT-003C — vision extraction and provider capability routing.

Original image: USER_SUPPLIED. OCR: MODEL_DERIVED transcription. Visual
description: MODEL_DERIVED interpretation, never evidence. Every test runs on
an isolated core (tests/isolation.py) whose vision route is a fake provider.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from sai.attachments import vision as vision_mod
from sai.models.schema import ImageInput, ModelRequest
from sai.runtime.schema import SaiRequest
from tests.isolation import FakeVision, isolated_core, use_vision
from tests.test_living_003 import concept, proposal, service
from tests.test_runtime_chat_003b import PAGES, make_pdf, up

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


GPS = {1: "N", 2: (25.0, 2.0, 30.0), 3: "E", 4: (121.0, 33.0, 50.0)}


def image(fmt: str = "PNG", size=(320, 200), exif: bool = False) -> bytes:
    im = Image.new("RGB", size, (240, 240, 240))
    buf = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x0112] = 6  # Orientation: rotate 90° CW to display
        ex[0x010F] = "SecretCam"  # Make
        ex[0x8825] = GPS  # GPS IFD
        im.save(buf, fmt, exif=ex.tobytes())
    else:
        im.save(buf, fmt)
    return buf.getvalue()


def turn(core, text, recs, monkeypatch, answer=None):
    prompts = []
    real = core.router.generate_request

    def spy(request, **kw):
        prompts.append(request.prompt)
        resp = real(request, **kw)
        if answer is not None:
            resp.text = answer
        return resp

    monkeypatch.setattr(core.router, "generate_request", spy)
    meta = {"attachments": [r.summary() for r in recs]}
    if core.attachments.vision is not None:
        # RUNTIME-CHAT-003D: a person who approved every route disclosed to them
        meta["vision_consent"] = core.attachments.vision.eligible()
    resp = core.handle(SaiRequest(input=text, metadata=meta))
    monkeypatch.undo()
    return resp, (prompts[-1] if prompts else "")


def events(core, run_id):
    return [(e.event_type.value if hasattr(e.event_type, "value") else e.event_type, e.safe_metadata)
            for e in core.events.get_events_for_run(run_id)]


# -- capability contract ---------------------------------------------------------------------


def test_8_text_only_routes_never_get_image_bytes(tmp_path: Path) -> None:
    from sai.models.providers.anthropic import AnthropicProvider
    from sai.models.providers.mock import MockProvider

    img = ImageInput(mime="image/png", data=image())
    req = ModelRequest(prompt="what is this", images=[img])
    assert MockProvider().generate_request(req).error_code == "VISION_UNSUPPORTED"
    assert AnthropicProvider(api_key="x").generate_request(req).error_code == "VISION_UNSUPPORTED"
    core = isolated_core(tmp_path)
    # a real OpenAI-compatible adapter, but a model not declared vision-capable (qwen-plus was seen
    # accepting an image and answering "No image provided") -> refused before any network call
    res = core.router.generate_vision(req, provider="fakevis", model="text-only-model")
    assert res.error_code == "VISION_UNSUPPORTED" and core.router.providers["fakevis"].calls == []
    assert "data=" not in repr(img) and "images=" not in repr(req)  # bytes never in a repr


def test_9_no_capable_or_no_credentials_is_an_honest_failure(tmp_path: Path, monkeypatch) -> None:
    fake = FakeVision(configured=False)
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image(), "shot.png")
    assert core.attachments.receipt(rec)["vision_egress"] is None
    resp, prompt = turn(core, "這張圖寫什麼？", [rec], monkeypatch)
    [r] = resp.metadata["attachment_reads"]
    assert (r["status"], r["failure_code"]) == ("UNREAD", "VISION_PROVIDER_UNAVAILABLE")
    assert fake.calls == [] and "[NOT READ] shot.png" in prompt
    assert not [t for t, _ in events(core, resp.run_id) if t.startswith("image.extract")]  # nothing ran


# -- sanitation --------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt,name,mime", [("PNG", "a.png", "image/png"), ("JPEG", "a.jpg", "image/jpeg"),
                                           ("WEBP", "a.webp", "image/jpeg")])
def test_1_png_jpeg_webp_read_through_the_declared_route(tmp_path: Path, monkeypatch, fmt, name, mime) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image(fmt), name)
    receipt = core.attachments.receipt(rec)
    assert receipt["vision_egress"] == {"provider": "fakevis", "model": "see-1",
                                        "egress_host": "fakevis.vision.example"}  # disclosed BEFORE sending
    resp, _ = turn(core, "看圖", [rec], monkeypatch)
    [sent] = fake.calls[0]["images"]
    assert sent.mime == mime and resp.metadata["attachment_reads"][0]["status"] == "READ"


def test_5_payload_has_no_exif_no_gps_and_keeps_orientation(tmp_path: Path, monkeypatch) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    raw = image("JPEG", size=(300, 120), exif=True)
    assert b"SecretCam" in raw and Image.open(io.BytesIO(raw)).getexif().get(0x8825)
    rec = up(core.attachments, raw, "gps.jpg")
    turn(core, "看圖", [rec], monkeypatch)
    [sent] = fake.calls[0]["images"]
    for marker in (b"Exif", b"SecretCam", b"GPS"):
        assert marker not in sent.data
    with Image.open(io.BytesIO(sent.data)) as out:
        assert not out.getexif() and "exif" not in out.info and "icc_profile" not in out.info
        assert out.size == (120, 300)  # orientation 6 applied, then forgotten


def test_6_payload_is_bounded(tmp_path: Path) -> None:
    blob = tmp_path / "big.png"
    blob.write_bytes(image("PNG", size=(4000, 3000)))
    img, meta = vision_mod.sanitize(blob, "png", {"max_side_px": 1600, "max_pixels": 2_400_000,
                                                  "max_payload_bytes": 3_500_000})
    assert max(img.width, img.height) <= 1600 and img.width * img.height <= 2_400_000
    assert len(img.data) <= 3_500_000 and meta["source_width"] == 4000


def test_4_corrupt_or_truncated_image_fails_cleanly(tmp_path: Path) -> None:
    blob = tmp_path / "broken.png"
    blob.write_bytes(image("PNG")[:120])
    with pytest.raises(ValueError, match="IMAGE_UNREADABLE"):
        vision_mod.sanitize(blob, "png", {})


def test_2_forged_giant_dimensions_blocked_by_003a(tmp_path: Path) -> None:
    from sai.attachments import AttachmentError

    core = isolated_core(tmp_path)
    with pytest.raises(AttachmentError) as err:
        up(core.attachments, image("PNG", size=(7000, 6000)), "huge.png")  # 42 MP > 40 MP
    assert err.value.code == "attachment_too_large"


# -- scope, cache, events ------------------------------------------------------------------------


def test_3_16_scope_before_egress_and_cache_reuse_without_fake_events(tmp_path: Path, monkeypatch) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    data = image("PNG")
    a = up(core.attachments, data, "a.png")
    foreign = up(core.attachments, data, "b.png", ws="another-ws")
    resp, _ = turn(core, "看圖", [foreign], monkeypatch)
    assert fake.calls == [] and resp.metadata["attachment_reads"][0]["failure_code"] == "attachment_not_found"  # OQ-031
    first, _ = turn(core, "看圖", [a], monkeypatch)
    kinds = [t for t, _ in events(core, first.run_id) if t.startswith("image.extract")]
    assert kinds == ["image.extract.started", "image.extract.completed"] and len(fake.calls) == 1
    started = next(m for t, m in events(core, first.run_id) if t == "image.extract.started")
    assert started["egress_host"] == "fakevis.vision.example" and started["provider"] == "fakevis"
    b = up(core.attachments, data, "copy.png")  # same bytes, new handle
    second, _ = turn(core, "再看一次", [b], monkeypatch)
    assert len(fake.calls) == 1  # cache hit: no second provider call
    assert not [t for t, _ in events(core, second.run_id) if t.startswith("image.extract")]
    assert second.metadata["attachment_reads"][0]["reused"] is True
    core.attachments.remove(a.attachment_id, core.workspace_id)
    third, _ = turn(core, "看圖", [a], monkeypatch)
    assert third.metadata["attachment_reads"][0]["failure_code"] == "attachment_expired" and len(fake.calls) == 1


def test_10_fallback_only_when_declared_and_every_hop_is_disclosed(tmp_path: Path, monkeypatch) -> None:
    primary, backup = FakeVision("prim", fail="QUOTA_EXHAUSTED"), FakeVision("back")
    core = isolated_core(tmp_path, vision=primary)
    use_vision(core, primary, backup, allow_fallback=False)
    rec = up(core.attachments, image(), "s.png")
    resp, _ = turn(core, "看圖", [rec], monkeypatch)
    assert resp.metadata["attachment_reads"][0]["failure_code"] == "VISION_PROVIDER_REJECTED"
    assert len(primary.calls) == 1 and backup.calls == []  # never silently to a second company
    # the refused route is now cooling down: with fallback allowed, it is skipped (not re-sent)
    use_vision(core, primary, backup, allow_fallback=True)
    resp, _ = turn(core, "看圖", [rec], monkeypatch)
    r = resp.metadata["attachment_reads"][0]
    assert r["status"] == "READ" and r["vision"]["provider"] == "back" and len(primary.calls) == 1
    assert [(a["provider"], a["sent"], a["outcome"]) for a in r["vision"]["attempts"]] == [
        ("prim", False, "SKIPPED"), ("back", True, "OK")]
    # a fresh runtime: primary is tried and fails, the declared fallback answers; both hosts disclosed
    p2, b2 = FakeVision("prim", fail="TIMEOUT"), FakeVision("back")
    core2 = isolated_core(tmp_path / "second", vision=p2)
    use_vision(core2, p2, b2, allow_fallback=True)
    rec2 = up(core2.attachments, image(), "s.png")
    resp, _ = turn(core2, "看圖", [rec2], monkeypatch)
    r = resp.metadata["attachment_reads"][0]
    assert [(a["provider"], a["sent"], a["outcome"]) for a in r["vision"]["attempts"]] == [
        ("prim", True, "FAILED"), ("back", True, "OK")]
    done = next(m for t, m in events(core2, resp.run_id) if t == "image.extract.completed")
    assert done["egress_hosts"] == ["back.vision.example", "prim.vision.example"]


# -- two representations, authority ------------------------------------------------------------


def test_11_screenshot_ocr_and_description_are_separate_sources(tmp_path: Path, monkeypatch) -> None:
    core = isolated_core(tmp_path)
    rec = up(core.attachments, image(), "shot.png")
    resp, prompt = turn(core, "圖上寫什麼", [rec], monkeypatch, answer="模型辨識出「範例文字 42」[S1]，畫面是白底 [S2]。")
    entries = {e["representation"]: e for e in core.last_run.citation_catalog}
    assert entries["ocr"]["title"] == "shot.png · 模型文字辨識" and entries["ocr"]["source_label"] == "模型文字辨識"
    assert entries["vision_description"]["title"] == "shot.png · 模型視覺解析"
    assert {e["authority"] for e in entries.values()} == {"MODEL_DERIVED"}
    assert all(e["url"] is None for e in entries.values())
    assert "You did NOT see it" in prompt and "fakevis/see-1" in prompt and "not evidence" in prompt
    assert [c["representation"] for c in resp.metadata["citations"]] == ["ocr", "vision_description"]


def test_12_photo_without_text_gets_no_invented_ocr(tmp_path: Path, monkeypatch) -> None:
    fake = FakeVision(reply={"image_kind": "photo", "visible_text": "", "description": "A beach at sunset.",
                             "uncertain": ""})
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image("JPEG"), "beach.jpg")
    resp, prompt = turn(core, "描述這張照片", [rec], monkeypatch)
    assert [e["representation"] for e in core.last_run.citation_catalog] == ["vision_description"]
    assert resp.metadata["attachment_reads"][0]["vision"]["ocr_state"] == "NO_VISIBLE_TEXT"
    assert "found no readable text" in prompt


def test_chart_numbers_are_flagged_as_model_readings(tmp_path: Path, monkeypatch) -> None:
    fake = FakeVision(reply={"image_kind": "chart", "visible_text": "營收 2025: 120\n2026: 150",
                             "description": "A bar chart with two bars.", "uncertain": "the 150 label is blurry"})
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image(), "chart.png")
    _, prompt = turn(core, "2026 營收多少", [rec], monkeypatch)
    assert "numbers read from a chart are the model's reading of the pixels and may be wrong" in prompt


def _growth_for(core, basis, concepts, tmp):
    g = service(tmp / "g", proposal(concepts=concepts))
    g.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
    outcome = g.from_conversation(thread_id="t", run_id="r", user_text="q", assistant_text="a", knowledge_basis=basis)
    return {c["title"]: c["provenance"] for c in g.list_candidates()}, outcome


def test_13_14_15_21_growth_authority(tmp_path: Path, monkeypatch) -> None:
    core = isolated_core(tmp_path, vision=FakeVision(reply={
        "image_kind": "screenshot", "visible_text": "訂單總額 3480 元", "uncertain": "",
        "description": "A receipt screenshot showing a total of 3480."}))
    rec = up(core.attachments, image(), "receipt.png")
    resp, _ = turn(core, "總額多少", [rec], monkeypatch)
    basis = [b for b in resp.metadata["knowledge_basis"] if b.get("attachment")]
    assert [b["representation"] for b in basis] == ["ocr", "vision_description"]  # -> M1, M2
    ref = f"file:{rec.sha256[:16]}"
    prov, outcome = _growth_for(core, basis, [
        concept("OCR Total", origin="SOURCE_GROUNDED", material="M1", support="訂單總額 3480 元",
                description="訂單總額 3480 元"),                                          # 13: quote in OCR
        concept("Wrong Figure", origin="SOURCE_GROUNDED", material="M1", support="訂單總額 3480 元",
                description="訂單總額 3980 元"),                                          # 13: figure absent
        concept("Self Quote", origin="SOURCE_GROUNDED", material="M2",
                support="A receipt screenshot showing a total of 3480"),                  # 14: description
        concept("By Ref", origin="SOURCE_GROUNDED", material=ref,
                support="showing a total of 3480"),                                       # 14: only in description
        concept("My Take", origin="ASSISTANT_INFERENCE"),                                 # 15
    ], tmp_path)
    assert prov["OCR Total"]["origin"] == "SOURCE_GROUNDED" and "[image_ocr, MODEL_DERIVED]" in prov["OCR Total"]["support"]
    for name in ("Wrong Figure", "Self Quote", "By Ref", "My Take"):
        assert prov[name]["origin"] == "ASSISTANT_INFERENCE", name
    reasons = [d["reason"] for d in outcome.downgraded]
    assert reasons.count("a model's visual description is an interpretation, not a source") == 1
    assert "the quote is not in M1" in reasons  # By Ref: named file ref, description filtered out, not in OCR
    assert all(c["status"] == "CANDIDATE" for c in service_candidates(core, tmp_path))  # 21: nothing confirmed


def service_candidates(core, tmp_path):
    return core.growth.list_candidates()


def test_17_mixed_pdf_and_failed_image(tmp_path: Path, monkeypatch) -> None:
    core = isolated_core(tmp_path, vision=FakeVision(fail="TIMEOUT"))
    pdf = up(core.attachments, make_pdf(PAGES), "plan.pdf")
    img = up(core.attachments, image(), "shot.png")
    resp, prompt = turn(core, "launch code 和圖片內容", [pdf, img], monkeypatch,
                        answer="代號 ZEBRA-42 [S3]，圖片寫著機密 [S4]。")
    reads = {r["display_name"]: (r["status"], r["failure_code"]) for r in resp.metadata["attachment_reads"]}
    assert reads == {"plan.pdf": ("READ", None), "shot.png": ("UNREAD", "VISION_TIMEOUT")}
    assert [c["title"] for c in resp.metadata["citations"]] == ["plan.pdf · 第 3 頁"]  # no image citation
    assert "[NOT READ] shot.png" in prompt


def test_19_20_no_bytes_exif_or_paths_outward_and_text_chat_unchanged(tmp_path: Path, monkeypatch) -> None:
    core = isolated_core(tmp_path)
    rec = up(core.attachments, image("JPEG", exif=True), "gps.jpg")
    resp, _ = turn(core, "看圖", [rec], monkeypatch)
    outward = json.dumps({"meta": resp.metadata, "events": [m for _, m in events(core, resp.run_id)],
                          "receipt": core.attachments.receipt(rec)}, ensure_ascii=False, default=str)
    for leak in ("SecretCam", "base64", "/9j/", "iVBOR", str(tmp_path), str(tmp_path).replace("\\", "\\\\")):
        assert leak not in outward, leak
    fresh = isolated_core(tmp_path / "fresh")  # the mock echoes prompts into history; use a clean thread
    plain, prompt = turn(fresh, "hello", [], monkeypatch)
    assert plain.metadata["attachment_reads"] == [] and "ATTACHED FILES" not in prompt
    core.attachments.vision = None  # a setup without vision: images stay unread, as in 003B
    resp, prompt = turn(core, "看圖", [rec], monkeypatch)
    assert resp.metadata["attachment_reads"][0]["status"] == "IMAGE" and "[IMAGE] gps.jpg" in prompt


def test_isolation_guard_rejects_the_real_workspace(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from tests.isolation import IsolationError, assert_isolated
    from tests.sandbox import REPO

    # A core whose Knowledge store would write into the real workspace (built
    # as a plain object: constructing the real store is itself refused now).
    fake = SimpleNamespace(knowledge=SimpleNamespace(root=REPO / "data" / "knowledge" / "workspace", persist=True))
    with pytest.raises(IsolationError):
        assert_isolated(fake, tmp_path)


def test_7_wire_format_of_the_real_adapter(tmp_path: Path) -> None:
    """The OpenAI-compatible adapter puts a sanitized image into content parts
    (data URI) — checked offline with an injected transport."""
    import base64

    import httpx

    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})

    p = OpenAICompatibleProvider(name="qwen", base_url="https://vision.example/v1", model="qwen3-vl-plus", api_key="k")
    img = ImageInput(mime="image/png", data=image())
    res = p.generate_request(ModelRequest(prompt="read", images=[img]),
                             http_client_factory=lambda **kw: httpx.Client(transport=httpx.MockTransport(handler)))
    assert res.status == "ok"
    [msg] = sent["body"]["messages"]
    assert msg["content"][0] == {"type": "text", "text": "read"}
    url = msg["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,") and base64.b64decode(url.split(",", 1)[1]) == img.data
