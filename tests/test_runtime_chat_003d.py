"""RUNTIME-CHAT-003D: backend seams for the attachment composer.

Image-egress consent is enforced by the runtime (not a decorative checkbox),
the pre-send receipt discloses both flows (image pixels -> vision route;
derived text -> answering engine), and thumbnails are sanitized server
derivatives. Isolated stores + fake vision providers throughout.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

from sai.runtime.schema import SaiRequest
from tests.isolation import FakeVision, isolated_core, use_vision
from tests.test_runtime_chat_003b import PAGES, make_pdf, up
from tests.test_runtime_chat_003c import image

ORIGIN = "http://localhost:5173"


def send(core, recs, consent):
    meta = {"attachments": [r.summary() for r in recs]}
    if consent is not None:
        meta["vision_consent"] = consent
    return core.handle(SaiRequest(input="看圖", metadata=meta))


def image_events(core, run_id):
    return [e for e in core.events.get_events_for_run(run_id)
            if str(getattr(e.event_type, "value", e.event_type)).startswith("image.extract")]


def test_18_no_consent_no_egress(tmp_path: Path) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image(), "s.png")
    resp = send(core, [rec], consent=None)
    [r] = resp.metadata["attachment_reads"]
    assert (r["status"], r["failure_code"]) == ("UNREAD", "VISION_CONSENT_REQUIRED")
    assert fake.calls == [] and image_events(core, resp.run_id) == []


def test_21_consent_for_an_older_route_does_not_cover_a_new_one(tmp_path: Path) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    rec = up(core.attachments, image(), "s.png")
    stale = [{"provider": "fakevis", "model": "see-0", "egress_host": "fakevis.vision.example"}]
    resp = send(core, [rec], consent=stale)
    assert resp.metadata["attachment_reads"][0]["failure_code"] == "VISION_ROUTE_CHANGED" and fake.calls == []
    other_host = [{"provider": "fakevis", "model": "see-1", "egress_host": "evil.example"}]
    assert send(core, [rec], consent=other_host).metadata["attachment_reads"][0]["failure_code"] == "VISION_ROUTE_CHANGED"
    ok = send(core, [rec], consent=core.attachments.vision.eligible())
    assert ok.metadata["attachment_reads"][0]["status"] == "READ" and len(fake.calls) == 1


def test_20_fallback_needs_its_own_approval(tmp_path: Path) -> None:
    primary, backup = FakeVision("prim", fail="TIMEOUT"), FakeVision("back")
    core = isolated_core(tmp_path, vision=primary)
    use_vision(core, primary, backup, allow_fallback=True)
    rec = up(core.attachments, image(), "s.png")
    only_primary = core.attachments.vision.eligible()[:1]
    resp = send(core, [rec], consent=only_primary)
    r = resp.metadata["attachment_reads"][0]
    assert r["failure_code"] == "VISION_TIMEOUT" and backup.calls == []
    assert ("back", False, "SKIPPED", "NOT_APPROVED") in [
        (a["provider"], a["sent"], a["outcome"], a["error_code"]) for a in r["vision"]["attempts"]]


def test_20_an_unticked_primary_is_skipped_and_the_ticked_fallback_answers(tmp_path: Path) -> None:
    primary, backup = FakeVision("prim"), FakeVision("back")
    core = isolated_core(tmp_path, vision=primary)
    use_vision(core, primary, backup, allow_fallback=True)
    rec = up(core.attachments, image(), "s.png")
    only_backup = core.attachments.vision.eligible()[1:]
    r = send(core, [rec], consent=only_backup).metadata["attachment_reads"][0]
    assert r["status"] == "READ" and primary.calls == [] and len(backup.calls) == 1
    assert ("prim", False, "SKIPPED", "NOT_APPROVED") in [
        (a["provider"], a["sent"], a["outcome"], a["error_code"]) for a in r["vision"]["attempts"]
    ]


def test_23_cached_derivation_needs_no_new_egress(tmp_path: Path) -> None:
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    data = image()
    first = up(core.attachments, data, "a.png")
    send(core, [first], consent=core.attachments.vision.eligible())
    again = up(core.attachments, data, "b.png")
    resp = send(core, [again], consent=None)
    r = resp.metadata["attachment_reads"][0]
    assert r["status"] == "READ" and r["reused"] is True and len(fake.calls) == 1


def test_19_receipt_discloses_image_route_fallbacks_and_answering_engine(tmp_path: Path, monkeypatch) -> None:
    primary, backup = FakeVision("prim"), FakeVision("back")
    core = isolated_core(tmp_path, vision=primary)
    use_vision(core, primary, backup, allow_fallback=True)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_for_prediction_only")
    from sai.models.routing import ModelRouter

    core.router.providers["groq"] = ModelRouter().providers["groq"]
    rec = up(core.attachments, image(), "s.png")
    receipt = core.attachments.receipt(rec)
    assert receipt["vision_egress"] == {"provider": "prim", "model": "see-1", "egress_host": "prim.vision.example"}
    assert receipt["vision_fallbacks"] == [{"provider": "back", "model": "see-1", "egress_host": "back.vision.example"}]
    ans = receipt["answer_route"]
    assert ans["provider"] == "groq" and ans["egress_host"] == "api.groq.com" and ans["external"] is True
    pdf = up(core.attachments, make_pdf(PAGES), "p.pdf")
    assert "vision_egress" not in core.attachments.receipt(pdf)


def test_22_no_vision_route_is_disclosed_as_none(tmp_path: Path) -> None:
    core = isolated_core(tmp_path, vision=FakeVision(configured=False))
    rec = up(core.attachments, image(), "s.png")
    receipt = core.attachments.receipt(rec)
    assert receipt["vision_egress"] is None and receipt["vision_fallbacks"] == []


def _http(base, path, *, method="GET", body=None, origin=ORIGIN, ctype="application/json"):
    headers = {"Content-Type": ctype}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(base + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _serve_with(tmp_path, fake):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    use_vision(core, fake)
    return httpd, core, base


def test_24_preview_is_a_sanitized_scoped_derivative(tmp_path: Path) -> None:
    httpd, core, base = _serve_with(tmp_path, FakeVision())
    try:
        raw = image("JPEG", size=(900, 500), exif=True)
        rec = up(core.attachments, raw, "gps.jpg")
        status, headers, body = _http(base, f"/v1/attachments/{rec.attachment_id}/preview")
        assert status == 200 and headers["Content-Type"] == "image/jpeg"
        assert headers["X-Content-Type-Options"] == "nosniff" and "no-store" in headers["Cache-Control"]
        with Image.open(io.BytesIO(body)) as im:
            assert max(im.size) <= 480 and not im.getexif()
        for marker in (b"Exif", b"SecretCam", b"GPS"):
            assert marker not in body
        assert body != raw
        assert _http(base, f"/v1/attachments/{rec.attachment_id}/preview", origin=None)[0] == 403
        assert _http(base, f"/v1/attachments/{rec.attachment_id}/preview", origin="https://evil.example")[0] == 403
        pdf = up(core.attachments, make_pdf(PAGES), "p.pdf")
        assert _http(base, f"/v1/attachments/{pdf.attachment_id}/preview")[0] == 415
        foreign = up(core.attachments, raw, "x.jpg", ws="another-ws")
        assert _http(base, f"/v1/attachments/{foreign.attachment_id}/preview")[0] == 404  # OQ-031: foreign = missing
        core.attachments.remove(rec.attachment_id, core.workspace_id)
        assert _http(base, f"/v1/attachments/{rec.attachment_id}/preview")[0] == 410
        assert _http(base, "/v1/attachments/..%2F..%2Fconfig/preview")[0] == 400
    finally:
        httpd.shutdown()


def test_18_http_chat_carries_consent_through(tmp_path: Path) -> None:
    fake = FakeVision()
    httpd, core, base = _serve_with(tmp_path, fake)
    try:
        rec = up(core.attachments, image(), "s.png")
        status, _, receipt = _http(base, f"/v1/attachments/{rec.attachment_id}")
        egress = json.loads(receipt)["attachment"]["vision_egress"]
        body = {"input": "看圖", "attachment_ids": [rec.attachment_id], "vision_consent": [egress]}
        status, _, raw = _http(base, "/v1/chat", method="POST", body=json.dumps(body).encode())
        reads = json.loads(raw)["response"]["metadata"]["attachment_reads"]
        assert status == 200 and reads[0]["status"] == "READ" and len(fake.calls) == 1
        body = {"input": "看圖", "attachment_ids": [up(core.attachments, image(size=(50, 50)), "t.png").attachment_id]}
        status, _, raw = _http(base, "/v1/chat", method="POST", body=json.dumps(body).encode())
        assert (
            json.loads(raw)["response"]["metadata"]["attachment_reads"][0]["failure_code"] == "VISION_CONSENT_REQUIRED"
        )
        assert len(fake.calls) == 1
    finally:
        httpd.shutdown()


def test_full_width_citation_markers_bind_like_ascii_ones():
    # found in the 003D browser smoke: a model wrote 【S1】, which leaked raw
    from sai.runtime.citations import finalize_citations

    catalog = [
        {"cite_id": "S1", "display_id": "1", "source_type": "SOURCE"},
        {"cite_id": "S2", "display_id": "2", "source_type": "SOURCE"},
    ]
    text, used, rejected = finalize_citations("卡片【S1】，同樣的文字［S2］，捏造【S9】。", catalog)
    assert text == "卡片[1]，同樣的文字[2]，捏造。"
    assert [c["cite_id"] for c in used] == ["S1", "S2"] and rejected == ["S9"]
