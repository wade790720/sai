"""Every connection loads the certificates once and still refuses a server that cannot prove who it is.

The servers run on this computer. The connection of each client is sent to them, and the name the client asked for
stays, so the check of the host name is the real one.
"""

from __future__ import annotations

import contextlib
import datetime
import ipaddress
import os
import socket
import ssl
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import certifi
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from sai.connectors.gdrive.client import DriveClient
from sai.connectors.gdrive.oauth import DriveError, DriveOAuth
from sai.connectors.web import fetch
from sai.connectors.youtube.client import YouTubeClient
from sai.connectors.youtube.gemini import GeminiTranscriptProvider
from sai.interfaces.mcp import server as mcp_server
from sai.models import base, embedding, model_catalog
from sai.models.providers.anthropic import AnthropicProvider
from sai.models.providers.openai import OpenAIProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.runtime import retrieval_service
from sai.runtime.read_now import FAILED, ReadNowService
from sai.runtime.reflex import JevProvider
from sai.runtime.search import BraveSearchAdapter, TavilySearchAdapter
from tests.test_living_004c_search import _core, _go, _run

HERE = "https://127.0.0.1:9"
MODEL = "https://model.example/v1"
HOSTS = (
    "www.googleapis.com",
    "oauth2.googleapis.com",
    "www.youtube.com",
    "generativelanguage.googleapis.com",
    "api.search.brave.com",
    "api.tavily.com",
    "api.typesafe.ai",
    "api.openai.com",
    "api.anthropic.com",
    "model.example",
    "page.example",
)


def _custom() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider("local_openai_compatible", MODEL, "m")


def _engine(url: str) -> embedding.OpenAICompatibleEmbedding:
    return embedding.OpenAICompatibleEmbedding(
        name="e", base_url=url, api_key="k", embedding_model="m", dim=1, rerank_model="r", rerank_url=""
    )


#: Every kind of connection, by what makes one request over it.
AWAY: dict[str, Callable[[], Any]] = {
    "search tavily": lambda: TavilySearchAdapter().search("q"),
    "search brave": lambda: BraveSearchAdapter().search("q"),
    "read a page": lambda: fetch.SafeFetcher().fetch("https://page.example/"),
    "drive file": lambda: DriveClient(lambda: "token").metadata("abcdefghijkl"),
    "drive token": lambda: DriveOAuth().access_token(),
    "drive disconnect": lambda: DriveOAuth().disconnect(),
    "youtube oembed": lambda: YouTubeClient(api_key="").metadata("aaaaaaaaaaa"),
    "youtube data api": lambda: YouTubeClient(api_key="k")._from_data_api("aaaaaaaaaaa"),
    "youtube transcript": lambda: GeminiTranscriptProvider(api_key="k").fetch("aaaaaaaaaaa"),
    "decision service": lambda: JevProvider().ask("s", {}),
    "model": lambda: _custom().generate("hi"),
    "model stream": lambda: _custom().generate("hi", on_chunk=lambda _text: None),
    "model openai": lambda: OpenAIProvider(api_key="test").generate("hi"),
    "model anthropic": lambda: AnthropicProvider(api_key="test").generate("hi"),
    "model check": lambda: _custom().available(),
    "model list": lambda: model_catalog.fetch_models(_custom()),
    "embedding": lambda: _engine(MODEL).embed(["hi"]),
}
#: Services on this computer. MCP refuses an https address, so the test puts one in its place.
ON_THIS_COMPUTER: dict[str, Callable[[], Any]] = {
    "retrieval health": lambda: retrieval_service.probe(_engine(f"{HERE}/v1")),
    "mcp": lambda: mcp_server._get("/v1/status", {}),
}
ALL = {**AWAY, **ON_THIS_COMPUTER}


def _ask(name: str) -> Any:
    try:
        return ALL[name]()
    except Exception as exc:
        return exc


def _certificate(
    folder: Path, name: str, *, hosts: tuple[str, ...] = HOSTS, days: int = 1, issuer: Any = None, ca: bool = False
) -> tuple[Path, Any]:
    """(PEM file with the key, (certificate, key)). Signed by `issuer`, or by itself."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    signer = issuer or (None, key)
    names: list[x509.GeneralName] = [*map(x509.DNSName, hosts)]
    if hosts == HOSTS:
        names.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer[0].subject if issuer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=10))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer[1].public_key()), critical=False)
    )
    if ca:
        usage = dict.fromkeys(
            ("key_encipherment", "content_commitment", "data_encipherment", "key_agreement", "encipher_only"), False
        )
        cert = cert.add_extension(
            x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, decipher_only=False, **usage),
            critical=True,
        )
    signed = cert.sign(signer[1], hashes.SHA256())
    path = folder / f"{name}.pem"
    path.write_bytes(
        signed.public_bytes(serialization.Encoding.PEM)
        + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return path, (signed, key)


@dataclass
class Servers:
    ca: Path
    another_ca: Path
    ports: dict[str, int] = field(default_factory=dict)
    #: One entry for each request that a server could read: the client had accepted its certificate.
    read: list[str] = field(default_factory=list)


@pytest.fixture(scope="module")
def servers(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Servers]:
    folder = tmp_path_factory.mktemp("certificates")
    ca_path, ca = _certificate(folder, "test-ca", ca=True)
    stranger_path, stranger = _certificate(folder, "stranger-ca", ca=True)
    files = {
        "good": _certificate(folder, "good", issuer=ca)[0],
        "expired": _certificate(folder, "expired", issuer=ca, days=-1)[0],
        "self-signed": _certificate(folder, "self-signed")[0],
        "another host": _certificate(folder, "another-host", issuer=ca, hosts=("other.example",))[0],
        "unknown issuer": _certificate(folder, "unknown-issuer", issuer=stranger)[0],
    }
    out = Servers(ca=ca_path, another_ca=stranger_path)

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            out.read.append(self.path)
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = do_GET

        def log_message(self, *_args: Any) -> None:
            return

    class Tls(ThreadingHTTPServer):
        def handle_error(self, *_args: Any) -> None:
            return  # a client that refuses the certificate ends the connection

    running = []
    for name, pem in files.items():
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(pem)
        httpd = Tls(("127.0.0.1", 0), Answer)
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        out.ports[name] = httpd.server_address[1]
        running.append(httpd)
    yield out
    for httpd in running:
        httpd.shutdown()
        httpd.server_close()


def _forget() -> None:
    base._load.cache_clear()
    fetch._tls_context.cache_clear()


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(name, raising=False)
    for name in ("TAVILY_API_KEY", "BRAVE_SEARCH_API_KEY", "GOOGLE_DRIVE_CLIENT_ID", "GOOGLE_DRIVE_CLIENT_SECRET"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("GOOGLE_DRIVE_REFRESH_TOKEN", "test")
    monkeypatch.setenv("TYPESAFE_API_KEY", "test")
    monkeypatch.setattr("sai.connectors.gdrive.oauth.remove_env_local", lambda _name: None)
    monkeypatch.setattr(mcp_server, "runtime_url", lambda: HERE)
    monkeypatch.setattr(fetch, "resolve_public", lambda _host, _port: "192.0.2.1")
    _forget()
    yield
    _forget()


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry for each load of the certificates."""
    seen: list[int] = []
    real = ssl.create_default_context

    def counted(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        seen.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counted)
    return seen


def test_a_certificate_file_taken_during_the_load_is_not_a_fault_of_the_site(monkeypatch: pytest.MonkeyPatch) -> None:
    def taken(_context: ssl.SSLContext, cafile: str | None = None) -> None:
        raise PermissionError(13, "another program holds the file", cafile)

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", taken)
    monkeypatch.setattr(ssl, "create_default_context", lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    with pytest.raises(fetch.FetchError) as said:
        fetch._tls_context(base.FileState("company.pem", b"certificates"))
    assert said.value.code == "CERTIFICATE_FILE"


def _send_to(monkeypatch: pytest.MonkeyPatch, port: int) -> None:
    real = socket.create_connection
    monkeypatch.setattr(
        socket, "create_connection", lambda _address, *args, **kwargs: real(("127.0.0.1", port), *args, **kwargs)
    )


def _trust(monkeypatch: pytest.MonkeyPatch, ca: Path) -> None:
    """The person's certificate file, and the list that services on this computer are checked with."""
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    monkeypatch.setattr(certifi, "where", lambda: str(ca))


@pytest.mark.parametrize("name", ALL)
def test_two_requests_behind_a_proxy_load_the_certificates_once(
    servers: Servers, monkeypatch: pytest.MonkeyPatch, loads: list[int], name: str
) -> None:
    for proxy in ("HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(proxy, "http://127.0.0.1:9")
    _send_to(monkeypatch, servers.ports["self-signed"])
    _ask(name)
    _ask(name)
    assert len(loads) == 1


@pytest.mark.parametrize("name", ALL)
def test_a_good_certificate_is_accepted_from_the_shared_load(
    servers: Servers, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    _trust(monkeypatch, servers.ca)
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    _ask(name)
    _ask(name)
    assert len(servers.read) == before + 2


@pytest.mark.parametrize("bad", ["expired", "self-signed", "another host", "unknown issuer"])
@pytest.mark.parametrize("name", ALL)
def test_a_bad_certificate_gets_no_request(
    servers: Servers, monkeypatch: pytest.MonkeyPatch, name: str, bad: str
) -> None:
    _trust(monkeypatch, servers.ca)
    before = len(servers.read)
    with monkeypatch.context() as good:
        _send_to(good, servers.ports["good"])
        _ask(name)
    assert len(servers.read) == before + 1
    _send_to(monkeypatch, servers.ports[bad])
    _ask(name)
    assert len(servers.read) == before + 1


@pytest.mark.parametrize("name", ON_THIS_COMPUTER)
def test_a_service_on_this_computer_reads_no_proxy_and_no_certificate_setting(
    servers: Servers, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    monkeypatch.setattr(certifi, "where", lambda: str(servers.ca))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "gone.pem"))
    asked: list[Any] = []
    real = socket.create_connection

    def connect(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        asked.append(address)
        return real(("127.0.0.1", servers.ports["good"]), *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", connect)
    before = len(servers.read)
    _ask(name)
    assert asked == [("127.0.0.1", 9)]
    assert len(servers.read) == before + 1


@pytest.fixture(params=["missing", "no certificate in it"])
def unreadable(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "company.pem"
    if request.param != "missing":
        path.write_text("nothing", encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    return path


def test_drive_search_and_youtube_say_that_the_certificate_file_cannot_be_read(unreadable: Path) -> None:
    for name in ("drive file", "drive token"):
        refused = _ask(name)
        assert isinstance(refused, DriveError)
        assert refused.code == "certificate_file"
    for name in ("search tavily", "search brave"):
        response = _ask(name)
        assert (response.error_code, response.billed) == ("CERTIFICATE_FILE", False)
    assert "SSL_CERT_FILE" in str(_ask("youtube transcript"))
    assert "SSL_CERT_FILE" in _ask("youtube oembed").warnings[0]


def test_research_says_why_it_did_not_search_and_counts_no_search(unreadable: Path, tmp_path: Path) -> None:
    core = _core(tmp_path, brave=BraveSearchAdapter())
    _go(core)
    search = _run(core)["search"]
    assert (search["refused"], search["calls"], search["cost"]) == ("CERTIFICATE_FILE", 0, 0)


@pytest.mark.parametrize("bad", ["missing", "no certificate in it", "the certificate of another company"])
@pytest.mark.parametrize("name", AWAY)
def test_a_file_that_is_repaired_in_place_works_without_a_restart(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, bad: str
) -> None:
    path = tmp_path / "company.pem"
    if bad != "missing":
        path.write_bytes(b"nothing" if bad == "no certificate in it" else servers.another_ca.read_bytes())
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    _ask(name)
    assert len(servers.read) == before
    path.write_bytes(servers.ca.read_bytes())
    _ask(name)
    assert len(servers.read) == before + 1


@pytest.mark.parametrize("name", AWAY)
def test_a_file_that_is_replaced_by_one_of_the_same_size_and_time_is_loaded(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path = tmp_path / "company.pem"
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    for ca, accepted in ((servers.another_ca, 0), (servers.ca, 1)):
        path.write_bytes(ca.read_bytes().ljust(4000, b"\n"))
        os.utime(path, ns=(10**18, 10**18))
        _ask(name)
        assert len(servers.read) == before + accepted


@contextlib.contextmanager
def _nobody_can_open(path: Path) -> Iterator[None]:
    """On Windows a program holds the file and shares it with nobody. Elsewhere the file cannot be read."""
    if sys.platform == "win32":
        import _winapi

        held = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
        try:
            yield
        finally:
            _winapi.CloseHandle(held)
    else:
        path.chmod(0)
        try:
            yield
        finally:
            path.chmod(0o600)


@pytest.mark.parametrize("name", AWAY)
def test_a_file_that_could_not_be_opened_works_as_soon_as_it_can(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path = tmp_path / "company.pem"
    path.write_bytes(servers.ca.read_bytes())
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    with _nobody_can_open(path):
        if os.name != "nt" and os.access(path, os.R_OK):
            pytest.skip("this account can read every file")
        _ask(name)
        assert len(servers.read) == before
    _ask(name)
    assert len(servers.read) == before + 1


def test_a_page_is_read_after_the_file_was_taken_only_during_the_load(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "company.pem"
    path.write_bytes(servers.ca.read_bytes())
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    load = ssl.create_default_context
    with contextlib.ExitStack() as taken:

        def load_while_taken() -> ssl.SSLContext:
            taken.enter_context(_nobody_can_open(path))
            return load()

        monkeypatch.setattr(ssl, "create_default_context", load_while_taken)
        _ask("read a page")
    monkeypatch.setattr(ssl, "create_default_context", load)
    if os.name != "nt" and len(servers.read) > before:
        pytest.skip("this account can read every file")
    _ask("read a page")
    assert len(servers.read) == before + 1


@pytest.mark.parametrize("damage", ["cut off", "not a letter"])
def test_a_page_trusts_no_certificate_that_openssl_refuses_from_the_file(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    good = servers.ca.read_bytes()
    path = tmp_path / "company.pem"
    path.write_bytes(good + good[:200] if damage == "cut off" else good[:100] + b"\xff" + good[100:])
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    before = len(servers.read)
    _ask("read a page")
    assert len(servers.read) == before


@pytest.mark.parametrize("api_key", ["", "test"], ids=["oembed", "data api"])
def test_a_youtube_link_says_that_the_certificate_file_cannot_be_read(
    unreadable: Path, monkeypatch: pytest.MonkeyPatch, api_key: str
) -> None:
    monkeypatch.setenv("YOUTUBE_API_KEY", api_key)
    source = ReadNowService(transcript_lookup=lambda _video: None).read("https://youtu.be/aaaaaaaaaaa")
    assert (source.status, source.failure_code) == (FAILED, "CERTIFICATE_FILE")
    assert "certificate file" in str(source.failure)


def test_a_context_that_does_not_read_the_setting_does_not_blame_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(certifi, "where", lambda: str(tmp_path / "gone.pem"))
    for trust_env in (False, True):
        with pytest.raises(base.CertificateFileError) as refused:
            base.tls_context(trust_env)
        assert "SSL_CERT_FILE" not in str(refused.value)
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "company.pem"))
    with pytest.raises(base.CertificateFileError, match="SSL_CERT_FILE"):
        base.tls_context(True)


def _router(**providers: Any) -> ModelRouter:
    router = ModelRouter()
    router.providers = providers
    return router


@pytest.mark.parametrize(
    "providers",
    [
        {"openai": lambda: OpenAIProvider(api_key="test")},
        {"anthropic": lambda: AnthropicProvider(api_key="test")},
        # Its availability check needs the file as well, so no request is made at all.
        {"qwen": lambda: OpenAICompatibleProvider("qwen", MODEL, "m", api_key="test")},
        # A service on another computer that never answered is not in the list of models to ask.
        {"local_openai_compatible": _custom},
    ],
    ids=["openai", "anthropic", "qwen", "custom service"],
)
def test_a_turn_says_that_the_certificate_file_cannot_be_read(unreadable: Path, providers: dict[str, Any]) -> None:
    result = _router(**{name: make() for name, make in providers.items()}).generate("hi")
    assert result.status == "error"
    assert result.error_code == "CERTIFICATE_FILE"
    assert "SSL_CERT_FILE" in str(result.error)


def test_a_repaired_file_is_enough_for_the_next_turn(
    servers: Servers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "company.pem"
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    _send_to(monkeypatch, servers.ports["good"])
    router = _router(qwen=OpenAICompatibleProvider("qwen", MODEL, "m", api_key="test"))
    assert router.generate("hi").error_code == "CERTIFICATE_FILE"
    path.write_bytes(servers.ca.read_bytes())
    before = len(servers.read)
    router.generate("hi")
    assert "/v1/chat/completions" in servers.read[before:]


def test_a_turn_without_a_model_still_says_so(unreadable: Path) -> None:
    here = OpenAICompatibleProvider("local_openai_compatible", "http://127.0.0.1:9/v1", "m")
    no_key = OpenAICompatibleProvider("qwen", MODEL, "m", api_key="")
    result = _router(local_openai_compatible=here, qwen=no_key).generate("hi")
    assert result.error_code == "NOT_CONFIGURED"


def test_a_redirect_to_an_internal_address_is_refused_after_the_shared_load(monkeypatch: pytest.MonkeyPatch) -> None:
    fetcher = fetch.SafeFetcher()
    asked: list[str] = []

    def one(_pool: Any, url: str, _deadline: float) -> str:
        asked.append(url)
        return "https://169.254.169.254/latest"

    monkeypatch.setattr(fetcher, "_one", one)
    for _ in range(2):
        with pytest.raises(fetch.FetchError) as refused:
            fetcher.fetch("https://page.example/")
        assert refused.value.code == "BLOCKED_ADDRESS"
    assert asked == ["https://page.example/"] * 2


def test_a_name_that_leads_to_an_internal_address_is_refused_after_the_shared_load(
    servers: Servers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _host, port, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", port))],
    )
    for _ in range(2):
        refused = _ask("read a page")
        assert isinstance(refused, fetch.FetchError)
        assert refused.code == "BLOCKED_ADDRESS"
