"""A question to the retrieval server on this computer costs no certificate load, and its stub refuses what it refuses.

RetrievalService.ready() asks up to two times a loop. One load takes about 0.2 s of processor time on Windows, and on a
busy computer that used up the 20 s that the retry tests of test_sai_435 give a start of 4 s."""

import ssl
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sai import retrieval_server
from sai.models.embedding import OpenAICompatibleEmbedding
from sai.runtime import retrieval_service
from tests.ports import free_port
from tests.retrieval_stub import STUB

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


def test_the_stub_refuses_a_flag_that_the_real_server_refuses(tmp_path: Path) -> None:
    stub = tmp_path / "server.py"
    stub.write_text(STUB, encoding="utf-8")
    flags = f"--host 127.0.0.1 --port {free_port()} --embed-model MOCK --rerank-model MOCK --bogus 1".split()
    for script in (stub, Path(retrieval_server.__file__)):
        command = [sys.executable, "-I", str(script), *flags]
        ended = subprocess.run(command, check=False, capture_output=True, text=True, timeout=20)
        assert ended.returncode != 0 and "--bogus" in ended.stderr, script
