"""SAI-V4-PRODUCTION-M5 (ADR-067): capture surface — pairing, capture token,
video/web Excerpt anchors and person-sent transcripts."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

import pytest

from sai.runtime import capture as capture_mod
from sai.runtime.capture import CaptureStore
from sai.runtime.core import SaiCore
from sai.runtime.excerpts import ExcerptStore, quote_hash
from sai.runtime.schema import SaiRequest
from tests.test_reset_context_workspace import _serve

UI = "http://localhost:5173"
EXT = "chrome-extension://" + "a" * 32
OTHER_EXT = "chrome-extension://" + "b" * 32
VID = "dQw4w9WgXcQ"
LINES = [{"t": 0, "text": "welcome back"}, {"t": 12.5, "text": "compound interest rewards"},
         {"t": 15, "text": "patient investors over decades"}, {"t": 300, "text": "thanks for watching"}]


def _req(method: str, url: str, body: Optional[dict] = None, origin: Optional[str] = UI,
         token: Optional[str] = None, raw: bool = False):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    if token:
        headers["X-Sai-Capture-Token"] = token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return (resp.status, json.loads(resp.read() or b"{}"), resp.headers) if raw else (
                resp.status, json.loads(resp.read() or b"{}"))
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read() or b"{}")
        return (exc.code, payload, exc.headers) if raw else (exc.code, payload)


def _core(tmp_path: Path, ws: str = "workspace.local-default") -> SaiCore:
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
                   capture=CaptureStore(persist=True, persist_dir=tmp_path / "capture"))
    core.growth.known_concepts = lambda: {}
    return core


def _pair(base: str, ext: str = EXT) -> str:
    status, body = _req("POST", f"{base}/v1/capture/pair")
    assert status == 201 and len(body["code"]) == 6 and body["code"].isdigit(), body
    status, done = _req("POST", f"{base}/v1/capture/pair/complete",
                        {"code": body["code"], "extension_origin": ext}, origin=ext)
    assert status == 201, done
    return done["token"]


def _video(quote: str = "compound interest rewards patient investors", **anchor) -> dict:
    return {"quote": quote, "note": "long game", "intent": "INSIGHT",
            "anchor": {"kind": "video", "source_ref": f"youtube:{VID}", "t_start": 12.5, **anchor}}


def _web(quote: str = "Small habits compound", **anchor) -> dict:
    return {"quote": quote, "note": "", "intent": "APPLY", "quote_origin": "USER_TEXT",
            "anchor": {"kind": "web", "url": "https://user:pw@example.com/a?token=abc&q=1#sec",
                       "exact": "Small  habits\ncompound", "prefix": "Why ", "suffix": " over time",
                       "title": "Habits", **anchor}}


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_pairing_happy_path_status_and_revoke(served, tmp_path):
    core, base = served
    assert _req("GET", f"{base}/v1/capture/status")[1] == {"ok": True, "paired": False}
    token = _pair(base)
    status, body = _req("GET", f"{base}/v1/capture/status")
    assert body["paired"] is True and body["extension_origin"] == EXT and body["paired_at"]
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT, token=token)[1] == {
        "ok": True, "paired": True, "workspace_label": core.workspace_id}
    stored = json.loads((tmp_path / "capture" / "pairing.json").read_text("utf-8"))
    assert token not in json.dumps(stored) and stored[core.workspace_id]["extension_origin"] == EXT
    # survives a restart (hash on disk)
    assert CaptureStore(persist_dir=tmp_path / "capture").check(core.workspace_id, token, EXT) is None
    assert _req("DELETE", f"{base}/v1/capture/pair")[1] == {"ok": True, "revoked": True}
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT, token=token)[0] == 401
    assert _req("POST", f"{base}/v1/capture/highlight", _web(), origin=EXT, token=token)[0] == 401


def test_pair_routes_need_the_ui_origin(served):
    _, base = served
    assert _req("POST", f"{base}/v1/capture/pair", origin=EXT)[0] == 403
    assert _req("POST", f"{base}/v1/capture/pair", origin=None)[0] == 403
    assert _req("DELETE", f"{base}/v1/capture/pair", origin="https://evil.example")[0] == 403
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT)[0] == 403


def test_wrong_expired_reused_code_and_origin_rules(served, monkeypatch):
    _, base = served
    code = _req("POST", f"{base}/v1/capture/pair")[1]["code"]
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    url = f"{base}/v1/capture/pair/complete"
    assert _req("POST", url, {"code": wrong, "extension_origin": EXT}, origin=EXT) == (
        401, {"ok": False, "error": "invalid_code"})
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=OTHER_EXT)[1]["error"] == "origin_mismatch"
    assert _req("POST", url, {"code": code, "extension_origin": "chrome-extension://xyz"},
                origin="chrome-extension://xyz")[0] == 403
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=UI)[0] == 403
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=EXT)[0] == 201
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=EXT)[0] == 401  # single use
    code = _req("POST", f"{base}/v1/capture/pair")[1]["code"]
    real = time.time
    monkeypatch.setattr(capture_mod.time, "time", lambda: real() + capture_mod.CODE_TTL_S + 1)
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=EXT)[0] == 401  # expired


def test_attempt_limit_burns_the_code(served):
    _, base = served
    code = _req("POST", f"{base}/v1/capture/pair")[1]["code"]
    url = f"{base}/v1/capture/pair/complete"
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    for _ in range(capture_mod.MAX_CODE_ATTEMPTS):
        assert _req("POST", url, {"code": wrong, "extension_origin": EXT}, origin=EXT)[0] == 401
    assert _req("POST", url, {"code": code, "extension_origin": EXT}, origin=EXT)[0] == 401


def test_repairing_replaces_the_old_token(served):
    _, base = served
    first = _pair(base)
    second = _pair(base, OTHER_EXT)
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT, token=first)[0] == 401
    assert _req("GET", f"{base}/v1/capture/status", origin=OTHER_EXT, token=second)[0] == 200


def test_token_with_wrong_origin_and_on_other_routes(served):
    core, base = served
    token = _pair(base)
    assert _req("POST", f"{base}/v1/capture/highlight", _web(), origin=OTHER_EXT, token=token) == (
        403, {"ok": False, "error": "forbidden_origin"})
    assert _req("POST", f"{base}/v1/capture/highlight", _web(), origin=UI, token=token)[0] == 403
    assert _req("POST", f"{base}/v1/capture/highlight", _web(), origin=EXT, token="nope")[0] == 401
    # the token opens nothing else
    assert _req("GET", f"{base}/v1/highlights", origin=EXT, token=token)[0] == 403
    assert _req("POST", f"{base}/v1/context", {"category": "GOAL", "title": "x", "content": "x"},
                origin=EXT, token=token)[0] == 403
    assert _req("DELETE", f"{base}/v1/capture/pair", origin=EXT, token=token)[0] == 403
    assert _req("GET", f"{base}/v1/capture/transcripts/{VID}", origin=EXT, token=token)[0] == 403
    assert _req("POST", f"{base}/v1/capture/pair", origin=EXT, token=token)[0] == 403
    assert core.excerpts.stats()["active"] == 0


def test_capture_status_without_origin_accepts_matching_token(served):
    """Chrome extension GETs often omit Origin; popup refresh must not wipe a good token."""
    _, base = served
    token = _pair(base)
    assert _req("GET", f"{base}/v1/capture/status", origin=None, token=token) == (
        200, {"ok": True, "paired": True, "workspace_label": "workspace.local-default"})
    assert _req("GET", f"{base}/v1/capture/status", origin=OTHER_EXT, token=token) == (
        403, {"ok": False, "error": "forbidden_origin"})
    assert _req("POST", f"{base}/v1/capture/highlight", _web(), origin=None, token=token)[0] == 201


def test_capture_highlight_web_shape_redaction_and_derived_origin(served):
    core, base = served
    token = _pair(base)
    status, body = _req("POST", f"{base}/v1/capture/highlight", _web(), origin=EXT, token=token)
    assert status == 201, body
    exc = body["excerpt"]
    assert exc["quote_origin"] == "WEB_PAGE"  # the client's USER_TEXT is ignored
    a = exc["anchor"]
    assert a["url"] == "https://example.com/a?token=REDACTED&q=1"  # userinfo, secret, fragment gone
    assert a["exact"] == "Small  habits\ncompound" and a["prefix"] == "Why " and a["title"] == "Habits"
    assert a["quote_hash"] == quote_hash("Small habits compound")
    for bad, err in [({"url": "javascript:alert(1)"}, "invalid_url"), ({"url": "ftp://x.y/a"}, "invalid_url"),
                     ({"url": "http://a:99999/x"}, "invalid_url"), ({"url": "http://a:b/"}, "invalid_url"),
                     ({"exact": "something else"}, "exact_must_equal_quote"),
                     ({"prefix": "p" * 65}, "prefix_too_long"), ({"suffix": "s" * 65}, "suffix_too_long"),
                     ({"title": "t" * 201}, "title_too_long")]:
        assert _req("POST", f"{base}/v1/capture/highlight", _web(**bad), origin=EXT, token=token) == (
            400, {"ok": False, "error": err})
    assert _req("POST", f"{base}/v1/capture/highlight", _web(quote="x" * 501, exact="x" * 501),
                origin=EXT, token=token)[0] == 400
    chat = _web()
    chat["anchor"] = {"kind": "chat", "thread_id": "thr_a", "message_id": "msg_a", "start": 0, "end": 1}
    assert _req("POST", f"{base}/v1/capture/highlight", chat, origin=EXT, token=token)[1]["error"] == \
        "anchor_kind_not_supported"
    # web anchors never through the Sai UI route
    assert _req("POST", f"{base}/v1/highlights", _web())[1]["error"] == "anchor_kind_not_supported"


def test_capture_highlight_video_shape(served):
    core, base = served
    token = _pair(base)
    status, body = _req("POST", f"{base}/v1/capture/highlight", _video(t_end=16), origin=EXT, token=token)
    assert status == 201, body
    assert body["excerpt"]["quote_origin"] == "TRANSCRIPT"
    assert body["excerpt"]["anchor"] == {"kind": "video", "source_ref": f"youtube:{VID}", "t_start": 12.5,
                                         "t_end": 16, "quote_hash": quote_hash(_video()["quote"])}
    for bad in [{"source_ref": "youtube:short"}, {"source_ref": f"vimeo:{VID}"}, {"t_start": -1},
                {"t_start": True}, {"t_start": "3"}, {"t_end": 1}]:
        assert _req("POST", f"{base}/v1/capture/highlight", _video(**bad), origin=EXT, token=token)[0] == 400


def test_ui_video_highlight_needs_the_stored_transcript_with_the_quote(served):
    core, base = served
    assert _req("POST", f"{base}/v1/highlights", _video()) == (404, {"ok": False, "error": "transcript_not_found"})
    core.capture.save_transcript(core.workspace_id, {"video_id": VID, "title": "T", "channel": "C", "lines": LINES})
    status, body = _req("POST", f"{base}/v1/highlights", _video())
    assert status == 201 and body["excerpt"]["quote_origin"] == "TRANSCRIPT", body
    assert _req("POST", f"{base}/v1/highlights", _video(quote="not said here"))[1]["error"] == "quote_not_in_transcript"
    # said in the video, but far from t_start
    assert _req("POST", f"{base}/v1/highlights", _video(quote="thanks for watching"))[1]["error"] == \
        "quote_not_in_transcript"


def test_transcript_store_get_delete_and_bounds(served, tmp_path):
    core, base = served
    token = _pair(base)
    url = f"{base}/v1/capture/transcript"
    body = {"video_id": VID, "title": "Money", "channel": "Chan", "lines": LINES}
    status, out = _req("POST", url, body, origin=EXT, token=token)
    assert status == 201 and out["transcript"]["lines"] == 4 and out["transcript"]["authority"] == "UNOFFICIAL"
    status, got = _req("GET", f"{base}/v1/capture/transcripts/{VID}")
    rec = got["transcript"]
    assert rec["claimed_origin"] == "youtube_caption_track_via_extension" and rec["workspace"] == core.workspace_id
    assert rec["lines"] == LINES and rec["received_at"]
    assert (tmp_path / "capture" / "transcripts" / f"{VID}.json").exists()
    for bad, err in [({"video_id": "../../etc"}, "invalid_video_id"), ({"lines": []}, "lines_required"),
                     ({"lines": [{"t": 5, "text": "a"}, {"t": 4, "text": "b"}]}, "invalid_line_time"),
                     ({"lines": [{"t": -1, "text": "a"}]}, "invalid_line_time"),
                     ({"lines": [{"t": 1, "text": "x" * 501}]}, "invalid_line_text"),
                     ({"lines": [{"t": i, "text": ""} for i in range(4001)]}, "too_many_lines"),
                     ({"title": "t" * 201}, "invalid_title")]:
        assert _req("POST", url, {**body, **bad}, origin=EXT, token=token) == (400, {"ok": False, "error": err})
    big = {**body, "lines": [{"t": i, "text": "字" * 140} for i in range(1200)]}  # ~500 KB in UTF-8
    assert _req("POST", url, big, origin=EXT, token=token)[0] == 413
    assert _req("POST", url, body, origin=OTHER_EXT, token=token)[0] == 403
    assert _req("GET", f"{base}/v1/capture/transcripts/{VID}", origin="https://evil.example")[0] == 403
    assert _req("DELETE", f"{base}/v1/capture/transcripts/{VID}") == (200, {"ok": True, "deleted": VID})
    assert _req("GET", f"{base}/v1/capture/transcripts/{VID}")[0] == 404
    assert _req("DELETE", f"{base}/v1/capture/transcripts/{VID}")[0] == 404
    assert not (tmp_path / "capture" / "transcripts" / f"{VID}.json").exists()


def test_workspace_isolation(tmp_path):
    shared = CaptureStore(persist_dir=tmp_path / "capture")
    shared.save_transcript("ws.a", {"video_id": VID, "lines": LINES})
    assert shared.transcript("ws.b", VID) is None and shared.transcript("ws.a", VID)["workspace"] == "ws.a"
    shared.save_transcript("ws.b", {"video_id": VID, "lines": LINES[:1]})
    assert len(shared.transcript("ws.a", VID)["lines"]) == 4  # not overwritten by the other Workspace
    assert shared.delete_transcript("ws.b", VID) and shared.transcript("ws.a", VID) is not None
    code = shared.new_code("ws.a")["code"]
    with pytest.raises(capture_mod.CaptureError):
        shared.complete("ws.b", code, EXT)
    token = shared.complete("ws.a", code, EXT)
    assert shared.check("ws.b", token, EXT) == (401, "capture_unauthorized")
    assert shared.pairing("ws.b") is None


def test_new_anchors_recall_with_citation_fields_and_never_growth(tmp_path):
    core = _core(tmp_path)
    web = core.create_excerpt(_web(quote="compound interest habits matter", exact="compound interest habits matter"),
                              via_capture=True)
    vid = core.create_excerpt(_video(), via_capture=True)
    # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so highlights are recalled into the prompt.
    assembled = core.assembler.assemble(SaiRequest(input="How do my compound interest habits help patient investors?"),
                                        core.session)
    entries = {e["excerpt_id"]: e for e in assembled.citation_catalog if e.get("excerpt")}
    assert entries[vid.id]["video_id"] == VID and entries[vid.id]["t_start"] == 12.5
    assert entries[vid.id]["quote_origin"] == "TRANSCRIPT"
    assert entries[web.id]["url"] == "https://example.com/a?token=REDACTED&q=1"
    assert "video transcript" in assembled.prompt and "on a web page" in assembled.prompt
    used = {u["excerpt_id"]: u for u in assembled.excerpts_used}
    assert used[vid.id]["video_id"] == VID and used[web.id]["url"].startswith("https://example.com/")
    assert not any("excerpt:" in str(b.get("source_id")) for b in assembled.knowledge_basis)
    # A WORLD question keeps them out of the prompt; they wait in the Librarian's catalogue.
    world = core.assembler.assemble(SaiRequest(input="How do compound interest habits help patient investors?"),
                                    core.session)
    assert world.question_type == "WORLD" and "video transcript" not in world.prompt
    assert {e["excerpt_id"] for e in world.relate_catalog} == {vid.id, web.id}
    assert core.growth.source_material(assembled.knowledge_basis) == []


def test_cors_preflight_for_the_extension_only_on_capture_routes(served):
    _, base = served

    def preflight(path: str, origin: str) -> Optional[str]:
        req = urllib.request.Request(f"{base}{path}", method="OPTIONS", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, x-sai-capture-token"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert "X-Sai-Capture-Token" in resp.headers["Access-Control-Allow-Headers"]
            return resp.headers.get("Access-Control-Allow-Origin")

    assert preflight("/v1/capture/pair/complete", EXT) == EXT  # before pairing
    assert preflight("/v1/capture/highlight", EXT) is None  # not paired yet
    token = _pair(base)
    assert preflight("/v1/capture/highlight", EXT) == EXT
    assert preflight("/v1/capture/highlight", OTHER_EXT) is None
    assert preflight("/v1/highlights", EXT) is None
    assert preflight("/v1/chat", EXT) is None
    # real responses: echoed only after the token check
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT, token=token, raw=True)[2][
        "Access-Control-Allow-Origin"] == EXT
    assert _req("GET", f"{base}/v1/capture/status", origin=EXT, token="bad", raw=True)[2].get(
        "Access-Control-Allow-Origin") is None
    assert _req("GET", f"{base}/v1/highlights", origin=EXT, token=token, raw=True)[2].get(
        "Access-Control-Allow-Origin") is None


def _hello(base: str, challenge: str, origin: Optional[str] = EXT):
    return _req("GET", f"{base}/v1/capture/hello?challenge={challenge}", origin=origin)


def test_hello_proves_the_pairing_without_a_token(served):
    import hashlib
    import hmac

    _, base = served
    challenge = "0f" * 16
    assert _hello(base, challenge) == (401, {"ok": False, "error": "not_paired"})
    token = _pair(base)
    status, body, headers = _req("GET", f"{base}/v1/capture/hello?challenge={challenge}", origin=EXT, raw=True)
    want = hmac.new(hashlib.sha256(token.encode()).digest(), challenge.encode(), hashlib.sha256).hexdigest()
    assert status == 200 and body == {"ok": True, "proof": want}
    assert headers["Access-Control-Allow-Origin"] == EXT
    assert token not in json.dumps(body)
    assert _hello(base, challenge, origin=OTHER_EXT) == (401, {"ok": False, "error": "not_paired"})
    assert _hello(base, challenge, origin=UI)[0] == 403
    # CAPTURE-HELLO-ORIGIN-001: Chrome background GETs often omit Origin; still prove.
    status_no_origin, body_no_origin = _hello(base, challenge, origin=None)
    assert status_no_origin == 200 and body_no_origin == {"ok": True, "proof": want}
    for bad in ("", "xyz", "A" * 32, "a" * 31, "a" * 129):
        assert _hello(base, bad) == (400, {"ok": False, "error": "invalid_challenge"}), bad


def test_hello_without_origin_proves_unique_pairing(served):
    """Chrome extension background GET /v1/capture/hello often has no Origin header."""
    import hashlib
    import hmac

    _, base = served
    challenge = "ab" * 16
    assert _hello(base, challenge, origin=None) == (401, {"ok": False, "error": "not_paired"})
    token = _pair(base)
    status, body = _hello(base, challenge, origin=None)
    want = hmac.new(hashlib.sha256(token.encode()).digest(), challenge.encode(), hashlib.sha256).hexdigest()
    assert status == 200 and body == {"ok": True, "proof": want}
    assert token not in json.dumps(body)
    # Present-but-wrong Origin still refused (ADR-067).
    assert _hello(base, challenge, origin=OTHER_EXT) == (401, {"ok": False, "error": "not_paired"})
    assert _hello(base, challenge, origin=UI)[0] == 403
    assert _hello(base, challenge, origin="https://evil.example")[0] == 403


def test_revoke_keeps_the_pairing_when_the_save_fails(tmp_path, monkeypatch):
    from sai.errors import PersistenceError

    store = CaptureStore(persist_dir=tmp_path / "capture")
    store.new_code("ws")
    code = store._codes["ws"]["code"]
    token = store.complete("ws", code, EXT)

    def fail(*_a, **_k):
        raise PersistenceError(subsystem="capture_store", operation="write", path_category="capture",
                               cause=OSError("disk full"))

    monkeypatch.setattr(store, "_write", fail)
    with pytest.raises(PersistenceError):
        store.revoke("ws")
    assert store.check("ws", token, EXT) is None  # memory still matches the disk
