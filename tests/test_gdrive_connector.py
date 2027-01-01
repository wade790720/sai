"""LIVING-002B (ADR-072): Google Drive Source Connector.

Never the real Google API: OAuth runs against an httpx.MockTransport and the
adapter reads from a fake Drive client.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pypdf import PdfReader, PdfWriter

from sai.attachments import extract
from sai.cognition.source import SourceProvider
from sai.connectors.gdrive import SCOPE, DriveAdapter, DriveClient, DriveError, DriveOAuth
from sai.connectors.gdrive import adapter as adapter_mod
from sai.connectors.gdrive.oauth import REFRESH_TOKEN_ENV
from sai.models.secrets import redact

UI = "http://localhost:5173"
DOC_ID = "1AbCdEfGhIjKlMnOpQrStUv"
_ENV = ("GOOGLE_DRIVE_CLIENT_ID", "GOOGLE_DRIVE_CLIENT_SECRET", "GOOGLE_DRIVE_API_KEY", "GOOGLE_DRIVE_APP_ID", REFRESH_TOKEN_ENV)


@pytest.fixture(autouse=True)
def _drive_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_SECRET", "GOCSPX-test-secret")
    yield
    for name in _ENV:
        os.environ.pop(name, None)


def _pdf(text: str) -> bytes:
    content = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET" if text else ""
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


class FakeDrive(DriveClient):
    def __init__(self) -> None:
        super().__init__(lambda: "")
        self.files: dict[str, tuple[dict, bytes]] = {}
        self.calls: list[tuple[str, str]] = []

    def add(self, file_id: str, mime: str, body: bytes, name: str = "Notes", **meta) -> None:
        self.files[file_id] = ({"id": file_id, "name": name, "mimeType": mime, "parents": ["folderX"],
                                "webViewLink": f"https://docs.google.com/document/d/{file_id}/edit",
                                "owners": [{"displayName": "Wade"}], **meta}, body)

    def metadata(self, file_id: str) -> dict:
        self.calls.append(("metadata", file_id))
        if file_id not in self.files:
            raise DriveError("not_found", "missing", status=404)
        return dict(self.files[file_id][0])

    def export(self, file_id: str, mime_type: str) -> bytes:
        self.calls.append(("export", mime_type))
        return self.files[file_id][1]

    def download(self, file_id: str) -> bytes:
        self.calls.append(("download", file_id))
        return self.files[file_id][1]


def _adapter(tmp_path: Path, fake: FakeDrive) -> DriveAdapter:
    return DriveAdapter(fake, cache_dir=tmp_path / "cache", staging_root=tmp_path / "staging")


class GoogleAuth:
    def __init__(self, *, refresh_error: str | None = None, revoke_status: int = 200) -> None:
        self.forms: list[dict[str, str]] = []
        self.refresh_error = refresh_error
        self.revoke_status = revoke_status
        self.challenge = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append(form)
        if request.url.path == "/revoke":
            return httpx.Response(self.revoke_status)
        if form.get("grant_type") == "authorization_code":
            digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            assert digest == self.challenge, "PKCE verifier does not match the challenge"
            return httpx.Response(200, json={"access_token": "ya29.first-access-token", "expires_in": 3600,
                                             "refresh_token": "1//refresh-token-value", "scope": SCOPE})
        if self.refresh_error:
            return httpx.Response(400, json={"error": self.refresh_error})
        return httpx.Response(200, json={"access_token": "ya29.refreshed-access-token", "expires_in": 3600})


def _connect(auth: GoogleAuth, clock=lambda: 1000.0) -> DriveOAuth:
    oauth = DriveOAuth(transport=httpx.MockTransport(auth), clock=clock)
    url = urlparse(oauth.begin("http://127.0.0.1:9999/v1/connectors/gdrive/callback"))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["scope"] == SCOPE and q["code_challenge_method"] == "S256" and q["access_type"] == "offline"
    auth.challenge = q["code_challenge"]
    oauth.complete(q["state"], "auth-code")
    return oauth


def test_connect_uses_pkce_and_drive_file_and_stores_only_the_refresh_token(tmp_path):
    auth = GoogleAuth()
    oauth = _connect(auth)
    assert oauth.status() == {"configured": True, "picker_configured": False, "connected": True, "scope": SCOPE}
    env_local = (Path(os.environ["SAI_ROOT"]) / ".env.local").read_text(encoding="utf-8")
    assert f"{REFRESH_TOKEN_ENV}=1//refresh-token-value" in env_local
    assert "ya29." not in env_local
    assert oauth.access_token() == "ya29.first-access-token"


def test_state_is_one_time_and_expires():
    auth = GoogleAuth()
    now = [1000.0]
    oauth = DriveOAuth(transport=httpx.MockTransport(auth), clock=lambda: now[0])
    state = parse_qs(urlparse(oauth.begin("http://127.0.0.1:1/cb")).query)["state"][0]
    with pytest.raises(DriveError) as unknown:
        oauth.complete("forged", "code")
    assert unknown.value.code == "bad_state"
    now[0] += 601
    with pytest.raises(DriveError) as expired:
        oauth.complete(state, "code")
    assert expired.value.code == "bad_state" and auth.forms == []


def test_not_configured_refuses_to_start(monkeypatch):
    monkeypatch.delenv("GOOGLE_DRIVE_CLIENT_ID")
    with pytest.raises(DriveError) as err:
        DriveOAuth().begin("http://127.0.0.1:1/cb")
    assert err.value.code == "not_configured"


def test_refresh_and_revoked_grant_disconnects():
    now = [1000.0]
    oauth = _connect(GoogleAuth(), clock=lambda: now[0])
    now[0] += 4000
    oauth._transport = httpx.MockTransport(GoogleAuth())
    assert oauth.access_token() == "ya29.refreshed-access-token"
    now[0] += 4000
    oauth._transport = httpx.MockTransport(GoogleAuth(refresh_error="invalid_grant"))
    with pytest.raises(DriveError) as err:
        oauth.access_token()
    assert err.value.code == "not_connected" and not oauth.connected()


@pytest.mark.parametrize("revoke_status,revoked", [(200, True), (500, False)])
def test_disconnect_revokes_and_always_forgets_locally(revoke_status, revoked):
    auth = GoogleAuth(revoke_status=revoke_status)
    oauth = _connect(auth)
    out = oauth.disconnect()
    assert out["revoked"] is revoked and out["removed_locally"] is True
    assert bool(out["hint"]) is not revoked
    assert auth.forms[-1] == {"token": "1//refresh-token-value"}
    assert not oauth.connected()
    assert REFRESH_TOKEN_ENV not in (Path(os.environ["SAI_ROOT"]) / ".env.local").read_text(encoding="utf-8")


def test_google_tokens_are_redacted():
    assert "ya29" not in redact("Bearer ya29.a0AfH6SMBxyz123456")
    assert "refresh" not in redact("token=1//0gRefreshTokenValue1234")


def test_client_is_read_only_and_keeps_403_and_404_apart():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        assert request.headers["Authorization"] == "Bearer tok"
        return httpx.Response({"forbidden1234": 403, "missing12345": 404}.get(request.url.path.split("/")[4], 200),
                              json={"id": "x"})

    client = DriveClient(lambda: "tok", transport=httpx.MockTransport(handler))
    with pytest.raises(DriveError) as write:
        client._get("/files/abcdefghij/permissions", {})
    assert write.value.code == "write_forbidden" and seen == []
    with pytest.raises(DriveError) as forbidden:
        client.metadata("forbidden1234")
    with pytest.raises(DriveError) as missing:
        client.metadata("missing12345")
    assert (forbidden.value.code, missing.value.code) == ("forbidden", "not_found")
    assert all(s.startswith("GET ") for s in seen)


def test_client_stops_at_the_size_cap():
    client = DriveClient(lambda: "tok", max_bytes=10,
                         transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 50)))
    with pytest.raises(DriveError) as err:
        client.download("abcdefghijk")
    assert err.value.code == "too_large"


def test_google_doc_stages_as_a_drive_envelope_and_unchanged_reimport_stages_nothing(tmp_path):
    fake = FakeDrive()
    fake.add(DOC_ID, adapter_mod.GOOGLE_DOC, b"# Plan\n\nCompound habits.", name="Plan")
    adapter = _adapter(tmp_path, fake)

    first = adapter.import_file(DOC_ID)
    assert first["status"] == "STAGED" and first["external_ref"] == f"google_drive:{DOC_ID}"
    assert ("export", "text/markdown") in fake.calls
    env = adapter.to_envelope(adapter.fetch(DOC_ID))
    assert env.provider is SourceProvider.GOOGLE_DRIVE and env.external_scope == "folder:folderX"
    manifest = json.loads((tmp_path / "staging" / first["run_id"] / "manifest.json").read_text("utf-8"))
    assert manifest["requested_destination_scope"]["kind"] == "workspace"

    again = adapter.import_file(DOC_ID)
    assert again["status"] == "UNCHANGED" and again["run_id"] == first["run_id"]
    assert [r["run_id"] for r in adapter.imports()] == [first["run_id"]]


def test_pdf_and_text_are_read(tmp_path):
    fake = FakeDrive()
    fake.add("pdfFile12345", adapter_mod.PDF, _pdf("Patient investors win"))
    fake.add("txtFile12345", "text/plain", "﻿plain words".encode())
    adapter = _adapter(tmp_path, fake)
    assert "Patient investors win" in adapter.fetch("pdfFile12345").text
    assert adapter.fetch("txtFile12345").text == "plain words"
    assert adapter.import_file("pdfFile12345")["status"] == "STAGED"


def _pages(*texts: str) -> bytes:
    writer, out = PdfWriter(), io.BytesIO()
    for text in texts:
        writer.add_page(PdfReader(io.BytesIO(_pdf(text))).pages[0])
    writer.write(out)
    return out.getvalue()


def test_a_drive_pdf_of_any_length_keeps_the_text_an_earlier_import_got(tmp_path):
    """The Library knows an earlier import by the hash of this text. An attached PDF ends at 200 pages."""
    body = _pages(
        "First page", "", ") Tj 0 -40 Td (  Second line) Tj 0 -40 Td (", *(f"Page {n}" for n in range(4, 221))
    )
    fake = FakeDrive()
    fake.add("longFile12345", adapter_mod.PDF, body)
    pages = [(page.extract_text() or "").strip() for page in PdfReader(io.BytesIO(body)).pages]
    assert _adapter(tmp_path, fake).fetch("longFile12345").text == "\n\n".join(p for p in pages if p)


@pytest.mark.parametrize("seconds, outcome", [(58, "STAGED"), (301, "pdf_timeout")])
def test_a_whole_book_gets_the_time_that_the_pages_of_a_scan_get(tmp_path, monkeypatch, seconds, outcome):
    class Slow(subprocess.Popen):
        def communicate(self, input=None, timeout=None):
            if timeout is not None and timeout < seconds:
                raise subprocess.TimeoutExpired(self.args, timeout)
            return super().communicate(input)

    fake = FakeDrive()
    fake.add("bookFile1234", adapter_mod.PDF, _pdf("Patient investors win"))
    monkeypatch.setattr(extract.subprocess, "Popen", Slow)
    try:
        got = _adapter(tmp_path, fake).import_file("bookFile1234")["status"]
    except DriveError as exc:
        got = exc.code
    assert got == outcome


@pytest.mark.parametrize("algorithm", ["RC4-128", "AES-128", "AES-256"])
def test_a_drive_pdf_that_only_forbids_printing_or_copying_is_read_and_one_with_a_password_is_not(tmp_path, algorithm):
    fake = FakeDrive()
    for file_id, password in (("noPrinting12", ""), ("locked123456", "secret")):
        writer, out = PdfWriter(clone_from=io.BytesIO(_pdf("Patient investors win"))), io.BytesIO()
        writer.encrypt(password, owner_password="owner", algorithm=algorithm)
        writer.write(out)
        fake.add(file_id, adapter_mod.PDF, out.getvalue())
    adapter = _adapter(tmp_path, fake)
    assert adapter.fetch("noPrinting12").text == adapter_mod.pdf_text(_pdf("Patient investors win"))
    with pytest.raises(DriveError) as err:
        adapter.fetch("locked123456")
    assert err.value.code == "pdf_encrypted"


@pytest.mark.parametrize("code", ["pdf_timeout", "pdf_too_complex", "pdf_worker_failed"])
def test_a_drive_pdf_over_a_limit_is_refused_with_its_reason_and_the_next_one_is_imported(tmp_path, monkeypatch, code):
    read = extract.run_pdf_worker
    many = ") Tj (a" * 900_000
    fake = FakeDrive()
    fake.add("bigFile123456", adapter_mod.PDF, _pdf(f"Harbour log {many if code == 'pdf_too_complex' else ''}"))
    fake.add("goodFile12345", adapter_mod.PDF, _pdf("Patient investors win"))
    adapter = _adapter(tmp_path, fake)
    small = {"pdf_timeout": {"pdf_timeout_s": 0.01}, "pdf_too_complex": {"pdf_worker_memory_bytes": 256 << 20}}
    with monkeypatch.context() as m:
        if code == "pdf_worker_failed":  # the memory limit cannot be set
            m.setattr(extract, "_windows_job", lambda *_a: None)
        few = small.get(code, {"pdf_worker_memory_bytes": 2**70})
        m.setattr(extract, "run_pdf_worker", lambda blob, limits: read(blob, replace(limits, **few)))
        with pytest.raises(DriveError) as err:
            adapter.import_file("bigFile123456")
    assert err.value.code == code
    assert not (tmp_path / "staging").exists() and adapter.imports() == []
    assert adapter.import_file("goodFile12345")["status"] == "STAGED"


@pytest.mark.parametrize("mime,body,meta,code", [
    ("application/vnd.google-apps.spreadsheet", b"", {}, "unsupported_type"),
    ("image/png", b"\x89PNG", {}, "unsupported_type"),
    (adapter_mod.PDF, _pdf(""), {}, "pdf_no_text"),
    ("text/plain", b"x", {"trashed": True}, "trashed"),
])
def test_other_files_are_refused_by_name(tmp_path, mime, body, meta, code):
    fake = FakeDrive()
    fake.add("someFile1234", mime, body, **meta)
    with pytest.raises(DriveError) as err:
        _adapter(tmp_path, fake).import_file("someFile1234")
    assert err.value.code == code
    assert not (tmp_path / "staging").exists()


def test_bad_file_id_never_reaches_drive(tmp_path):
    fake = FakeDrive()
    with pytest.raises(DriveError):
        _adapter(tmp_path, fake).import_file("../../etc/passwd")
    assert fake.calls == []


def test_connector_grows_nothing():
    """The adapter only stages; the runtime route activates the import (ADR-134 point 10)."""
    src = "".join(p.read_text(encoding="utf-8") for p in Path(adapter_mod.__file__).parent.glob("*.py"))
    for forbidden in ("CognitivePlane", "promote_bundle", "sai.runtime", "candidates"):
        assert forbidden not in src


def _req(method: str, url: str, body: dict | None = None, origin: str | None = UI):
    headers = {"Content-Type": "application/json", **({"Origin": origin} if origin else {})}
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=10) as r:
            raw = r.read()
            return r.status, json.loads(raw) if r.headers.get_content_type() == "application/json" else raw.decode()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, json.loads(raw) if exc.headers.get_content_type() == "application/json" else raw.decode()


@pytest.fixture
def served(monkeypatch, tmp_path):
    from sai.runtime import server as srv
    from tests.test_audit_corr_001 import _serve

    fake = FakeDrive()
    fake.add(DOC_ID, adapter_mod.GOOGLE_DOC, b"# Plan\n\nCompound habits over decades. DRIVETOKEN5531.", name="Plan")
    auth = GoogleAuth()
    oauth = DriveOAuth(transport=httpx.MockTransport(auth))
    monkeypatch.setattr(srv, "_GDRIVE_OAUTH", oauth)
    adapter = DriveAdapter(fake, cache_dir=tmp_path / "gdrive")
    monkeypatch.setattr(srv, "_gdrive_adapter", lambda core: adapter)
    httpd, core, base = _serve(tmp_path)
    yield base, auth, oauth, core
    httpd.shutdown()


def test_http_connect_callback_import_is_active_and_can_be_turned_off(served):
    """A Drive import is active on arrival (ADR-134 point 10); picking it again leaves it off (ADR-138 point 6)."""
    from sai.runtime.schema import SaiRequest

    base, auth, oauth, core = served
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert status == 200 and body["configured"] and not body["connected"] and body["imports"] == []

    status, body = _req("POST", f"{base}/v1/connectors/gdrive/connect", {})
    q = {k: v[0] for k, v in parse_qs(urlparse(body["auth_url"]).query).items()}
    assert q["redirect_uri"] == f"{base}/v1/connectors/gdrive/callback"
    auth.challenge = q["code_challenge"]
    status, page = _req("GET", f"{base}/v1/connectors/gdrive/callback?state={q['state']}&code=abc", origin=None)
    assert status == 200 and "已連線" in page and "1//" not in page and "ya29" not in page

    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})
    assert status == 200 and body["import"]["status"] == "STAGED" and body["import"]["active"] is True, body
    run_id = body["import"]["run_id"]
    sid = f"source.ingest.{run_id}"
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert body["connected"] and [(i["run_id"], i["active"]) for i in body["imports"]] == [(run_id, True)]
    assert "1//" not in json.dumps(body) and "ya29" not in json.dumps(body)

    def shelved() -> dict[str, bool]:
        return {row["id"]: row["off"] for row in _req("GET", f"{base}/v1/library/sources")[1]["sources"]}

    def answered() -> bool:
        run = core.handle(SaiRequest(input="根據資料 DRIVETOKEN5531")).run
        return any(row.get("source_id") == sid for row in run.knowledge_used)

    assert shelved() == {sid: False} and answered()
    assert core.auto_growth._source_check()(sid) is None

    assert _req("POST", f"{base}/v1/library/sources/{sid}/deactivate", {})[0] == 200
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert [(i["run_id"], i["active"]) for i in body["imports"]] == [(run_id, False)]
    assert shelved() == {sid: True} and not answered()
    assert core.auto_growth._source_check()(sid) is not None

    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})
    assert status == 200 and body["import"]["status"] == "UNCHANGED" and body["import"]["state"] == "off", body
    assert shelved() == {sid: True} and not answered()

    status, body = _req("DELETE", f"{base}/v1/connectors/gdrive/connection")
    assert status == 200 and body["revoked"] and not oauth.connected()


def test_http_errors_and_guards(served, monkeypatch):
    base, _auth, _oauth, _core = served
    status, page = _req("GET", f"{base}/v1/connectors/gdrive/callback?state=forged&code=abc", origin=None)
    assert status == 400 and "已經過期" in page and "has expired" in page and "bad_state" not in page
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": "missingFile1"})
    assert status == 404 and body["error"] == "not_found"
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID}, origin="https://evil.example")
    assert status == 403
    monkeypatch.setenv("GOOGLE_DRIVE_API_KEY", "AIza-test")
    monkeypatch.setenv("GOOGLE_DRIVE_APP_ID", "123456")
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/picker", {}, origin=None)
    assert status == 403
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/picker", {})
    assert status == 409 and body["error"] == "not_connected"


def test_http_callback_names_the_certificate_file_and_shows_no_code(served, monkeypatch, tmp_path):
    base, _auth, _oauth, _core = served
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "gone.pem"))
    _status, body = _req("POST", f"{base}/v1/connectors/gdrive/connect", {})
    state = parse_qs(urlparse(body["auth_url"]).query)["state"][0]
    status, page = _req("GET", f"{base}/v1/connectors/gdrive/callback?state={state}&code=abc", origin=None)
    assert status == 400
    assert "讀不到這台電腦設定的憑證檔" in page and "cannot read the certificate file" in page
    assert "certificate_file" not in page


def _signed_in(base, auth):
    _status, body = _req("POST", f"{base}/v1/connectors/gdrive/connect", {})
    q = {k: v[0] for k, v in parse_qs(urlparse(body["auth_url"]).query).items()}
    auth.challenge = q["code_challenge"]
    _req("GET", f"{base}/v1/connectors/gdrive/callback?state={q['state']}&code=abc", origin=None)


def test_a_random_code_that_looks_like_a_key_reaches_google_whole(served, monkeypatch):
    """The code of a sign-in is random, so a few in many thousand hold "sk-" and enough characters after it."""
    base, _auth, _oauth, _core = served
    state = "vfg9j-jOsk-BK_bbp4xIWuiipB-B1rQE"
    monkeypatch.setattr("sai.connectors.gdrive.oauth.pysecrets.token_urlsafe", lambda _n: state)
    url = _req("POST", f"{base}/v1/connectors/gdrive/connect", {})[1]["auth_url"]
    assert parse_qs(urlparse(url).query)["state"] == [state]


def test_http_picker_gets_its_token_unscrubbed(served, monkeypatch):
    base, auth, oauth, _core = served
    monkeypatch.setenv("GOOGLE_DRIVE_API_KEY", "AIza-test")
    monkeypatch.setenv("GOOGLE_DRIVE_APP_ID", "123456")
    _signed_in(base, auth)
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/picker", {})
    assert (status, body) == (200, {"ok": True, **oauth.picker_session(), "consent": None})


def _drive_states(base):
    return {i["run_id"]: i["state"] for i in _req("GET", f"{base}/v1/connectors/gdrive/status")[1]["imports"]}


def test_a_file_deleted_in_the_library_is_not_shown_active_and_a_repick_does_not_bring_it_back(served):
    """S2: Library delete wins over a Drive re-pick, and the card says so."""
    base, auth, _oauth, core = served
    _signed_in(base, auth)
    first = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]
    sid = f"source.ingest.{first['run_id']}"
    status, _ = _req("POST", f"{base}/v1/library/sources/{sid}/delete", {"confirm": True})
    assert status == 200
    assert _drive_states(base) == {first["run_id"]: "deleted"}

    again = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]
    assert again["active"] is False and again["activated"] is False
    assert not core.library._visible(sid)
    assert _drive_states(base) == {first["run_id"]: "deleted"}


def test_a_drive_file_whose_text_looks_broken_is_in_use_like_a_local_one(served):
    from sai.runtime import server as srv

    base, auth, _oauth, core = served
    _signed_in(base, auth)
    fake = srv._gdrive_adapter(core).client
    fake.add("1GarbledFileIdAbcdefghij", adapter_mod.GOOGLE_DOC, ("\ufffd" * 40 + "abc").encode(), name="Garbled")
    body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": "1GarbledFileIdAbcdefghij"})[1]["import"]
    assert body["active"] is True and body["activated"] is True
    assert _drive_states(base)[body["run_id"]] == "active"
    assert f"source.ingest.{body['run_id']}" in {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}


@pytest.mark.parametrize("stop", ["_activate", "_shelve_activated"])
def test_the_next_start_finishes_a_drive_import_that_stopped(served, monkeypatch, stop):
    from sai.runtime import server as srv
    from sai.runtime import staged_activation
    from sai.runtime.routes import gdrive

    base, auth, _oauth, core = served
    _signed_in(base, auth)
    monkeypatch.setattr(staged_activation, "DriveAdapter", lambda *_a, **_kw: srv._gdrive_adapter(core))
    with monkeypatch.context() as patch:
        patch.setattr(gdrive, stop, lambda *_a: False)
        run_id = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]["run_id"]
    sid = f"source.ingest.{run_id}"
    assert core.library._current(sid) is None
    for _ in range(2):
        assert staged_activation.activate_staged(core) is True
        assert _drive_states(base) == {run_id: "active"}
        assert [row["id"] for row in core.library.list_sources() if row["active"]] == [sid]

    assert _req("POST", f"{base}/v1/library/sources/{sid}/deactivate", {})[0] == 200
    assert staged_activation.activate_staged(core) is True and _drive_states(base) == {run_id: "off"}
    again = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]
    assert again["state"] == "off" and again["activated"] is False


@pytest.mark.parametrize("stop", ["before the Library row", "before the queue"])
@pytest.mark.parametrize("consent", ["before the import", "after the import"])
def test_a_stopped_drive_import_joins_the_queue_only_under_an_earlier_consent(served, monkeypatch, consent, stop):
    from sai.runtime import server as srv
    from sai.runtime import staged_activation
    from sai.runtime.routes import gdrive
    from tests.knowledge.test_auto_growth import Model, turn_on, use
    from tests.knowledge.test_lib_grant_chain_001 import _router

    base, auth, _oauth, core = served
    core.growth.enabled = True
    use(core, _router())
    core.router.providers["qwen"] = Model("qwen", "qwen-a")
    _signed_in(base, auth)
    monkeypatch.setattr(staged_activation, "DriveAdapter", lambda *_a, **_kw: srv._gdrive_adapter(core))
    if consent == "before the import":
        turn_on(base)
    with monkeypatch.context() as patch:
        if stop == "before the queue":
            patch.setattr(core.auto_growth, "on_activated", lambda _ids: None)
        else:
            patch.setattr(gdrive, "_shelve_activated", lambda *_a: False)
        run_id = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]["run_id"]
    sid = f"source.ingest.{run_id}"
    assert (core.library._current(sid) is None) is (stop == "before the Library row")
    if consent == "after the import":
        turn_on(base)
    assert staged_activation.activate_staged(core) is True
    assert core.library._current(sid) is not None and _drive_states(base) == {run_id: "active"}
    waiting = {item["source_id"] for item in core.auto_growth.queue().pending()}
    assert waiting == ({sid} if consent == "before the import" else set())


@pytest.mark.parametrize("state", ["pending", "sent", "done", "skipped", "failed", "uncertain", "taken away"])
def test_a_start_queues_no_drive_file_again(served, monkeypatch, state):
    from sai.runtime import server as srv
    from sai.runtime import staged_activation
    from tests.knowledge.test_auto_growth import Model, turn_on, use
    from tests.knowledge.test_lib_grant_chain_001 import _router

    base, auth, _oauth, core = served
    core.growth.enabled = True
    use(core, _router())
    core.router.providers["qwen"] = Model("qwen", "qwen-a")
    _signed_in(base, auth)
    monkeypatch.setattr(staged_activation, "DriveAdapter", lambda *_a, **_kw: srv._gdrive_adapter(core))
    turn_on(base)
    run_id = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})[1]["import"]["run_id"]
    auto = core.auto_growth
    items = auto.queue().pending()
    assert {item["source_id"] for item in items} == {f"source.ingest.{run_id}"} and len(items) == 2
    if state == "taken away":
        assert _req("POST", f"{base}/v1/library/sources/source.ingest.{run_id}/deactivate", {})[0] == 200
    else:
        for item in items:
            auto._set(item, state)
    before = auto.file.read_bytes()
    for _ in range(2):
        assert staged_activation.activate_staged(core) is True
    assert auto.file.read_bytes() == before
