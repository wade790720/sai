"""Model requests load the TLS certificates once, not once per request.

Python 3.11 and up on Windows ships OpenSSL 3, where one load takes over half a second. httpx loads them for every
client and for every proxy in the environment, so the first check of the local model took so long that a chat turn
was told no provider is available.
"""

from __future__ import annotations

import ssl
from collections.abc import Callable
from pathlib import Path
from typing import Any

import certifi
import httpx
import pytest

from sai.models import base, embedding, model_catalog
from sai.models.providers.anthropic import AnthropicProvider
from sai.models.providers.openai import OpenAIProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.runtime.core import SaiCore

NOBODY = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def loads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, NOBODY)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    for name in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(name, raising=False)
    seen: list[int] = []
    real = ssl.create_default_context

    def counted(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        seen.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counted)

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    if hasattr(base, "tls_context"):
        base.tls_context.cache_clear()
    return seen


def _custom(url: str = "https://e.example/v1") -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider("local_openai_compatible", url, "m")


def _engine(url: str) -> embedding.OpenAICompatibleEmbedding:
    return embedding.OpenAICompatibleEmbedding(
        name="e", base_url=url, api_key="k", embedding_model="m", dim=1, rerank_model="r", rerank_url=""
    )


#: Each way a model request leaves Sai. The connection is refused.
REQUESTS: dict[str, Callable[[], Any]] = {
    "available": lambda: _custom().available(),
    "generate": lambda: _custom().generate("hi").error_code,
    "https on this computer": lambda: _custom("https://127.0.0.1:9/v1").generate("hi").error_code,
    "stream": lambda: _custom().generate("hi", on_chunk=lambda _text: None).error_code,
    "openai": lambda: OpenAIProvider(api_key="test").generate("hi").error_code,
    "anthropic": lambda: AnthropicProvider(api_key="test").generate("hi").error_code,
    "model list": lambda: model_catalog.fetch_models(_custom()),
    "embedding": lambda: _engine("https://e.example/v1").embed(["hi"]),
    "embedding on this computer": lambda: _engine(f"{NOBODY}/v1").embed(["hi"]),
}


def _kind(request: str) -> Any:
    """What the caller gets: the answer or error code, or the code or type of what is raised."""
    try:
        return REQUESTS[request]()
    except Exception as exc:
        return getattr(exc, "code", None) or type(exc)


@pytest.mark.parametrize("request_name", REQUESTS)
def test_two_requests_behind_a_proxy_load_the_certificates_once(loads: list[int], request_name: str) -> None:
    _kind(request_name)
    _kind(request_name)
    assert len(loads) == 1


@pytest.mark.parametrize("trust_env", [True, False])
def test_the_shared_context_still_checks_the_server(trust_env: bool) -> None:
    context = base.tls_context(trust_env)
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True


@pytest.fixture(params=["missing", "invalid"])
def bad_file(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> type[OSError]:
    """SSL_CERT_FILE names a file that is gone or holds no certificate. Returns the error that loading it raises."""
    path = tmp_path / "company.pem"
    if request.param == "invalid":
        path.write_text("no certificate", encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(path))
    return ssl.SSLError if request.param == "invalid" else FileNotFoundError


def test_sai_starts_with_a_bad_certificate_file(bad_file: type[OSError]) -> None:
    retriever = SaiCore(prefer_mock=True, development_mode=True).assembler.hybrid_retriever
    assert retriever is not None
    assert isinstance(retriever.embedder, embedding.OpenAICompatibleEmbedding)


@pytest.mark.parametrize("url", ["https://e.example/v1", f"{NOBODY}/v1"])
def test_building_the_embedding_engine_loads_no_certificates(loads: list[int], url: str) -> None:
    _engine(url)
    assert loads == []


@pytest.mark.parametrize("request_name", REQUESTS)
def test_a_bad_certificate_file_fails_the_request_and_is_read_again_once_repaired(
    bad_file: type[OSError], request_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    raised = request_name in ("available", "model list", "embedding")
    # An engine on this computer does not read the environment, so the file does not matter to it.
    unaffected = request_name == "embedding on this computer"
    assert _kind(request_name) == ("NETWORK" if unaffected else bad_file if raised else "UNKNOWN")

    monkeypatch.setenv("SSL_CERT_FILE", certifi.where())
    assert _kind(request_name) == {"available": False, "model list": "UNREACHABLE"}.get(request_name, "NETWORK")
