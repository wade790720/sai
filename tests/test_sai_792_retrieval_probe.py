"""A question to the retrieval server on this computer costs no certificate load.

RetrievalService.ready() asks up to two times a loop. One load takes about 0.2 s of processor time on Windows, and on a
busy computer that used up the 20 s that the retry tests of test_sai_435 give a start of 4 s."""

import ssl
from typing import Any

import pytest

from sai.models.embedding import OpenAICompatibleEmbedding
from sai.runtime import retrieval_service
from tests.ports import free_port

pytestmark = pytest.mark.quick


def test_asking_the_server_again_loads_no_certificates_again(monkeypatch: pytest.MonkeyPatch) -> None:
    loads = 0
    load = ssl.create_default_context

    def counted(*args: Any, **kwargs: Any) -> ssl.SSLContext:
        nonlocal loads
        loads += 1
        return load(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counted)
    base = f"http://127.0.0.1:{free_port()}/v1"
    engine = OpenAICompatibleEmbedding(
        name="local_retrieval",
        base_url=base,
        api_key="local",
        embedding_model="MOCK",
        dim=1024,
        rerank_model="MOCK",
        rerank_url=f"{base}/reranks",
    )
    assert [retrieval_service.probe(engine) for _ in range(3)] == ["free"] * 3
    assert loads <= 1
