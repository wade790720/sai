"""SAI-368. Hybrid retrieval runs against Sai's own OpenAI-compatible embed + rerank
server with no cloud key; cloud Qwen is a backup engine picked by configuration.

The server here is a MOCK on loopback that speaks the same HTTP shape as the
self-hosted Qwen3-Embedding-0.6B / Qwen3-Reranker-0.6B server; it records every
request so a test can say exactly which text reached it.
"""

from __future__ import annotations

import json
import math
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models import embedding
from sai.models.routing import ModelRouter
from sai.runtime.core import SaiCore
from sai.runtime.hybrid_retriever import RELEVANCE_MIN
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import build_workspace
from tests.test_retrieval_hybrid_001 import MEANING, SOURCES, ZH_COMPOST

pytestmark = pytest.mark.quick

WS_A, WS_B = "workspace.a", "workspace.b"
SOURCES_B = {"source.tea": ("Tea brewing", "Steep green tea for 2 minutes.")}
EMBED, RERANK = "Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Reranker-0.6B"


def _meaning(text: str, dim: int) -> list[float]:
    vec = [0.0] * dim
    vec[3] = 0.01
    for word, n in MEANING.items():
        if word in text.lower():
            vec[n] = 1.0
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec]


class _OwnServer(BaseHTTPRequestHandler):
    """MOCK self-hosted retrieval server. Rerank scores follow the Qwen3-Reranker sigmoid scale:
    a passage that shares the question's meaning near 0.99, any other near 0.001."""

    seen: list[dict] = []
    # Close-per-request resets loopback connections on Windows (ADR-052).
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler API
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append({"path": self.path, "auth": self.headers.get("Authorization"), **body})
        if self.path == "/v1/embeddings":
            dim = int(body["dimensions"])
            answer = {"data": [{"index": i, "embedding": _meaning(t, dim)} for i, t in enumerate(body["input"])],
                      "usage": {"total_tokens": sum(len(t) for t in body["input"])}}
        elif self.path == "/v1/reranks":
            q = _meaning(body["query"], 4)[:3]
            answer = {"results": [{"index": i, "relevance_score": 0.99 if any(
                a and b for a, b in zip(q, _meaning(d, 4)[:3])) else 0.001} for i, d in enumerate(body["documents"])]}
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        raw = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args) -> None:
        return


@pytest.fixture
def own_server(monkeypatch):
    _OwnServer.seen = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _OwnServer)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("SAI_RETRIEVAL_BASE_URL", f"http://127.0.0.1:{httpd.server_address[1]}/v1")
    try:
        yield _OwnServer.seen
    finally:
        httpd.shutdown()
        httpd.server_close()


def _core(tmp_path: Path, workspace_id: str) -> SaiCore:
    root = tmp_path / "ws"
    build_workspace(root, scope_id=WS_A, concepts=[], sources=SOURCES)
    build_workspace(root, scope_id=WS_B, concepts=[], sources=SOURCES_B)
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False,
                   knowledge=WorkspaceKnowledgeStore(persist_dir=root), workspace_id=workspace_id)
    core.assembler.hybrid_retriever.index_root = tmp_path / "vector_index"
    return core


def _grant(core: SaiCore) -> dict:
    preview = core.library_jobs.retrieval_preview()
    return core.library_jobs.grant(consent={k: preview[k] for k in ("purpose", "provider", "models", "egress_host")})


def _turn(core: SaiCore, question: str) -> dict:
    response = core.handle(SaiRequest(input=question))
    summary = core.run_summary(response.run_id)
    return {"retrieval": summary["retrieval"], "sources": summary["knowledge_sources_used"]}


def _sent_texts(seen: list[dict]) -> str:
    return " ".join(json.dumps(r, ensure_ascii=False) for r in seen)


# ------------------------------------------------------------------ configuration

def test_the_shipped_engine_is_sais_own_server_and_needs_no_cloud_key(monkeypatch) -> None:
    monkeypatch.delenv("SAI_RETRIEVAL_BASE_URL")
    assert not os.environ.get("DASHSCOPE_API_KEY")
    engine = embedding.from_router(ModelRouter())
    assert (engine.name, engine.self_hosted, engine.host, engine.dim) == ("local_retrieval", True, "127.0.0.1", 1024)
    assert (engine.embedding_model, engine.rerank_model) == (EMBED, RERANK)
    assert (engine.base_url, engine.rerank_url) == ("http://127.0.0.1:8091/v1", "http://127.0.0.1:8091/v1/reranks")


def test_sai_retrieval_base_url_moves_the_server_and_the_reranker_with_it(monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_BASE_URL", "https://retrieval.sai.example/v1")
    engine = embedding.from_router(ModelRouter())
    assert (engine.host, engine.rerank_url) == ("retrieval.sai.example", "https://retrieval.sai.example/v1/reranks")


def test_cloud_qwen_is_a_backup_engine_with_its_own_models_and_key(monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PROVIDER", "qwen")
    assert embedding.from_router(ModelRouter()) is None  # no DashScope key: no cloud engine
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-not-a-real-key")
    engine = embedding.from_router(ModelRouter())
    assert (engine.name, engine.self_hosted, engine.dim) == ("qwen", False, 512)
    assert (engine.embedding_model, engine.rerank_model) == ("text-embedding-v4", "qwen3-rerank")
    assert engine.host.startswith("dashscope")


def test_an_unknown_engine_name_is_no_engine(monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PROVIDER", "nowhere")
    assert embedding.from_router(ModelRouter()) is None


# ------------------------------------------------------------------ runtime

def test_hybrid_turns_on_against_sais_own_server_without_a_dashscope_key(tmp_path: Path, own_server) -> None:
    assert not os.environ.get("DASHSCOPE_API_KEY")
    core = _core(tmp_path, WS_A)
    preview = core.library_jobs.retrieval_preview()
    assert {k: preview[k] for k in ("provider", "models", "egress_host", "self_hosted", "problem")} == {
        "provider": "local_retrieval", "models": [EMBED, RERANK], "egress_host": "127.0.0.1",
        "self_hosted": True, "problem": None}
    assert _turn(core, ZH_COMPOST)["retrieval"].items() >= {"mode": "lexical", "reason": "no_grant"}.items()
    assert own_server == []

    _grant(core)
    turn = _turn(core, ZH_COMPOST)
    assert turn["retrieval"]["mode"] == "hybrid" and turn["sources"] == ["source.compost"]
    assert {r["path"] for r in own_server} == {"/v1/embeddings", "/v1/reranks"}
    assert {r["auth"] for r in own_server} == {"Bearer local"}
    assert {r["model"] for r in own_server} == {EMBED, RERANK}
    assert {r["dimensions"] for r in own_server if r["path"] == "/v1/embeddings"} == {1024}


def test_a_privacy_setting_for_model_vendors_does_not_stop_sais_own_server(tmp_path: Path, own_server) -> None:
    core = _core(tmp_path, WS_A)
    core.router.config["privacy_preference"]["balanced"]["allow"] = ["mock"]
    _grant(core)
    assert core.library_jobs.retrieval_preview()["problem"] is None
    assert _turn(core, ZH_COMPOST)["retrieval"]["mode"] == "hybrid"


def test_the_floor_of_half_holds_on_the_self_hosted_reranker_scale(tmp_path: Path, own_server) -> None:
    assert RELEVANCE_MIN == 0.5
    core = _core(tmp_path, WS_A)
    _grant(core)
    turn = _turn(core, "How many days until the invoice is due?")
    assert turn["retrieval"]["mode"] == "hybrid" and turn["retrieval"]["kept"] == 0
    assert turn["retrieval"]["top_score"] < RELEVANCE_MIN and turn["sources"] == []


def test_two_workspaces_on_one_server_never_mix_text_index_or_grant(tmp_path: Path, own_server) -> None:
    a, b = _core(tmp_path, WS_A), _core(tmp_path, WS_B)
    _grant(a)
    assert _turn(a, ZH_COMPOST)["sources"] == ["source.compost"]
    assert b.library_jobs.retrieval_preview()["grant"] is None  # A's consent is not B's
    assert _turn(b, "Steep green tea")["retrieval"].items() >= {"mode": "lexical", "reason": "no_grant"}.items()
    sent_for_a = len(own_server)
    assert "green tea" not in _sent_texts(own_server).lower()

    _grant(b)
    turn = _turn(b, ZH_COMPOST)
    assert turn["retrieval"]["mode"] == "hybrid" and "source.compost" not in turn["sources"]
    sent_for_b = _sent_texts(own_server[sent_for_a:])
    assert "green tea" in sent_for_b.lower()
    for _title, text in SOURCES.values():
        assert text not in sent_for_b
    folders = {p.parent.parent.name for p in (tmp_path / "vector_index").rglob("index.bin")}
    assert folders == {WS_A, WS_B}
