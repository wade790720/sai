"""LIVING-002B (ADR-071): Google Drive Source Connector.

Never the real Google API: OAuth runs against an httpx.MockTransport and the
adapter reads from a fake Drive client.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from sai.cognition.source import SourceProvider
from sai.connectors.gdrive import SCOPE, DriveAdapter, DriveClient, DriveError, DriveOAuth
from sai.connectors.gdrive import adapter as adapter_mod
from sai.connectors.gdrive.oauth import REFRESH_TOKEN_ENV
from sai.models.secrets import redact
from sai.runtime.core import SaiCore

UI = "http://localhost:5173"
DOC_ID = "1AbCdEfGhIjKlMnOpQrStUv"
_ENV = ("GOOGLE_DRIVE_CLIENT_ID", "GOOGLE_DRIVE_CLIENT_SECRET", "GOOGLE_DRIVE_API_KEY", "GOOGLE_DRIVE_APP_ID", REFRESH_TOKEN_ENV)


@pytest.fixture(autouse=True)
def _drive_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_SECRET", "GOCSPX-test-secret")
    yield
    for name in _ENV:  # upsert/remove_env_local write os.environ directly
        os.environ.pop(name, None)


def _pdf(text: str) -> bytes:
    """A one-page PDF whose page shows `text` (empty text = no text layer)."""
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


class FakeDrive:
    """Stands in for DriveClient: metadata plus bytes per file id."""

    def __init__(self) -> None:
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
    return DriveAdapter(fake, cache_dir=tmp_path / "cache", staging_root=tmp_path / "staging")  # type: ignore[arg-type]


# -- OAuth ------------------------------------------------------------------


class GoogleAuth:
    """Mock token + revoke endpoints; records every form it received."""

    def __init__(self, *, refresh_error: Optional[str] = None, revoke_status: int = 200) -> None:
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
    assert "ya29." not in env_local  # the access token stays in memory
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
    assert expired.value.code == "bad_state" and auth.forms == []  # never reached Google


def test_not_configured_refuses_to_start(monkeypatch):
    monkeypatch.delenv("GOOGLE_DRIVE_CLIENT_ID")
    with pytest.raises(DriveError) as err:
        DriveOAuth().begin("http://127.0.0.1:1/cb")
    assert err.value.code == "not_configured"


def test_refresh_and_revoked_grant_disconnects():
    now = [1000.0]
    oauth = _connect(GoogleAuth(), clock=lambda: now[0])
    now[0] += 4000  # access token expired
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


# -- client ------------------------------------------------------------------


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


# -- adapter -----------------------------------------------------------------


def test_google_doc_stages_as_a_drive_envelope_and_unchanged_reimport_stages_nothing(tmp_path):
    fake = FakeDrive()
    fake.add(DOC_ID, adapter_mod.GOOGLE_DOC, "# Plan\n\nCompound habits.".encode(), name="Plan")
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
    """An import stages; growth waits for the person's Activate (ADR-064)."""
    src = "".join(p.read_text(encoding="utf-8") for p in Path(adapter_mod.__file__).parent.glob("*.py"))
    for forbidden in ("CognitivePlane", "promote_bundle", "sai.runtime", "candidates"):
        assert forbidden not in src


# -- HTTP --------------------------------------------------------------------


def _req(method: str, url: str, body: Optional[dict] = None, origin: Optional[str] = UI):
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
    from tests.test_reset_context_workspace import _serve

    fake = FakeDrive()
    fake.add(DOC_ID, adapter_mod.GOOGLE_DOC, "# Plan\n\nCompound habits over decades.".encode(), name="Plan")
    auth = GoogleAuth()
    oauth = DriveOAuth(transport=httpx.MockTransport(auth))
    monkeypatch.setattr(srv, "_GDRIVE_OAUTH", oauth)
    monkeypatch.setattr(srv, "_gdrive_adapter", lambda core: DriveAdapter(fake))  # type: ignore[arg-type]
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.local-default")
    core.growth.known_concepts = lambda: {}
    httpd, base = _serve(monkeypatch, core)
    yield base, auth, oauth
    httpd.shutdown()


def test_http_connect_callback_import_activate(served):
    base, auth, oauth = served
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert status == 200 and body["configured"] and not body["connected"] and body["imports"] == []

    status, body = _req("POST", f"{base}/v1/connectors/gdrive/connect", {})
    q = {k: v[0] for k, v in parse_qs(urlparse(body["auth_url"]).query).items()}
    assert q["redirect_uri"] == f"{base}/v1/connectors/gdrive/callback"
    auth.challenge = q["code_challenge"]
    status, page = _req("GET", f"{base}/v1/connectors/gdrive/callback?state={q['state']}&code=abc", origin=None)
    assert status == 200 and "已連線" in page and "1//" not in page and "ya29" not in page

    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID})
    assert status == 200 and body["import"]["status"] == "STAGED", body
    run_id = body["import"]["run_id"]
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert body["connected"] and [(i["run_id"], i["active"]) for i in body["imports"]] == [(run_id, False)]
    assert "1//" not in json.dumps(body) and "ya29" not in json.dumps(body)

    status, _ = _req("POST", f"{base}/v1/knowledge/{run_id}/activate", {})
    assert status == 200
    status, body = _req("GET", f"{base}/v1/connectors/gdrive/status")
    assert body["imports"][0]["active"] is True

    status, body = _req("DELETE", f"{base}/v1/connectors/gdrive/connection")
    assert status == 200 and body["revoked"] and not oauth.connected()


def test_http_errors_and_guards(served, monkeypatch):
    base, _auth, _oauth = served
    status, page = _req("GET", f"{base}/v1/connectors/gdrive/callback?state=forged&code=abc", origin=None)
    assert status == 400 and "bad_state" in page
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": "missingFile1"})
    assert status == 404 and body["error"] == "not_found"
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/import", {"file_id": DOC_ID}, origin="https://evil.example")
    assert status == 403
    # The Picker token goes to the Sai UI origin only.
    monkeypatch.setenv("GOOGLE_DRIVE_API_KEY", "AIza-test")
    monkeypatch.setenv("GOOGLE_DRIVE_APP_ID", "123456")
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/picker", {}, origin=None)
    assert status == 403
    status, body = _req("POST", f"{base}/v1/connectors/gdrive/picker", {})
    assert status == 409 and body["error"] == "not_connected"
