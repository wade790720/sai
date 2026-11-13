"""Embedding and reranking behind one provider-neutral interface.

Retrieval code sees only `EmbeddingProvider`: `embed` turns texts into
vectors, `rerank` scores passages against a question. Which service does it
is configuration (`retrieval:` in config/models.yaml).
"""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.parse import urljoin

import httpx

from sai.models.errors import classify_response
from sai.models.schema import ProviderErrorCode
from sai.models.secrets import get_api_key, redact

#: The call-log stage of every embedding and rerank call.
TASK_TYPE = "library_retrieval"


class EmbeddingError(RuntimeError):
    """The provider did not answer or answered in a wrong shape. The caller falls back.

    `code` is a ProviderErrorCode value. The retriever maps quota, a missing or
    refused key, and a timeout onto distinct reasons. Anything else stays provider_error.
    """

    def __init__(self, message: str, *, code: str = ProviderErrorCode.PROVIDER_ERROR.value) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Embedded:
    vectors: list[list[float]]
    tokens: int


@dataclass(frozen=True)
class Reranked:
    #: (index into the documents given, relevance from 0 to 1), best first.
    scores: list[tuple[int, float]]
    tokens: int


class EmbeddingProvider(ABC):
    name: str
    embedding_model: str
    rerank_model: str
    dim: int
    #: Where requests go, for the grant's egress check ("local" sends nothing out).
    host: str
    #: Sai's own retrieval server, not a model vendor: no chat provider's privacy rule or switch applies.
    self_hosted: bool = False

    @abstractmethod
    def embed(self, texts: list[str]) -> Embedded:
        ...

    @abstractmethod
    def rerank(self, query: str, documents: list[str]) -> Reranked:
        ...


class OpenAICompatibleEmbedding(EmbeddingProvider):
    """`POST {base_url}/embeddings` (the OpenAI shape) and a rerank endpoint
    that takes `{model, query, documents}` and returns `results[{index, relevance_score}]`."""

    def __init__(self, *, name: str, base_url: str, api_key: str, embedding_model: str, dim: int,
                 rerank_model: str, rerank_url: str, timeout: float = 10.0, self_hosted: bool = False,
                 http_client_factory: Optional[Callable[..., Any]] = None,
                 on_call: Optional[Callable[[str, bool, float, int], None]] = None) -> None:
        self.name, self.embedding_model, self.rerank_model, self.dim = name, embedding_model, rerank_model, dim
        self.self_hosted = self_hosted
        self.base_url, self.rerank_url = base_url.rstrip("/"), rerank_url
        self.host = httpx.URL(self.base_url).host
        self._api_key, self._timeout = api_key, timeout
        self._client_factory = http_client_factory or httpx.Client
        self._on_call = on_call  # (model, ok, latency_ms, tokens): bookkeeping only

    def _post(self, url: str, model: str, payload: dict[str, Any]) -> dict[str, Any]:
        start, ok, tokens = time.perf_counter(), False, 0
        try:
            with self._client_factory(timeout=self._timeout) as client:
                resp = client.post(url, json={"model": model, **payload},
                                   headers={"Authorization": f"Bearer {self._api_key}"})
            if resp.status_code != 200:
                code, message = classify_response(resp)
                raise EmbeddingError(f"{model}: HTTP {resp.status_code} {message}", code=code.value)
            body = resp.json()
            tokens = int((body.get("usage") or {}).get("total_tokens") or 0)
            ok = True
            return body
        except httpx.TimeoutException as exc:
            raise EmbeddingError(f"{model}: timed out", code=ProviderErrorCode.TIMEOUT.value) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise EmbeddingError(f"{model}: {redact(str(exc))}") from exc
        finally:
            if self._on_call is not None:
                self._on_call(model, ok, (time.perf_counter() - start) * 1000, tokens)

    def embed(self, texts: list[str]) -> Embedded:
        body = self._post(f"{self.base_url}/embeddings", self.embedding_model,
                          {"input": texts, "dimensions": self.dim, "encoding_format": "float"})
        try:
            rows = sorted(body["data"], key=lambda r: r["index"])
            vectors = [[float(x) for x in r["embedding"]] for r in rows]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError(f"{self.embedding_model}: unreadable answer") from exc
        if len(vectors) != len(texts) or any(len(v) != self.dim for v in vectors):
            raise EmbeddingError(f"{self.embedding_model}: wrong shape")
        return Embedded(vectors, int((body.get("usage") or {}).get("total_tokens") or 0))

    def rerank(self, query: str, documents: list[str]) -> Reranked:
        body = self._post(self.rerank_url, self.rerank_model,
                          {"query": query, "documents": documents, "top_n": len(documents)})
        try:
            scores = [(int(r["index"]), float(r["relevance_score"])) for r in body["results"]]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError(f"{self.rerank_model}: unreadable answer") from exc
        if any(not 0 <= i < len(documents) for i, _score in scores):
            raise EmbeddingError(f"{self.rerank_model}: wrong shape")
        return Reranked(sorted(scores, key=lambda s: -s[1]), int((body.get("usage") or {}).get("total_tokens") or 0))


#: The key sent to Sai's own retrieval server when its engine names no key.
SELF_HOSTED_KEY = "local"


def from_router(router: Any) -> Optional[EmbeddingProvider]:
    """The engine `retrieval.provider` picks in config/models.yaml (or SAI_RETRIEVAL_PROVIDER).
    An engine with a base_url is Sai's own server (SAI_RETRIEVAL_BASE_URL moves it) and needs
    no third-party key; any other engine uses the chat provider of its name, key and base URL.
    None when the engine is not configured or a cloud engine has no key."""
    cfg = (getattr(router, "config", None) or {}).get("retrieval") or {}
    name = (os.environ.get("SAI_RETRIEVAL_PROVIDER") or "").strip() or str(cfg.get("provider") or "")
    engine = (cfg.get("engines") or {}).get(name) or {}
    if not (engine.get("embedding_model") and engine.get("rerank_model")):
        return None
    self_hosted = bool(engine.get("base_url"))
    if self_hosted:
        api_key = get_api_key(str(engine.get("api_key_env") or "")) or SELF_HOSTED_KEY
        base_url = (os.environ.get("SAI_RETRIEVAL_BASE_URL") or "").strip() or str(engine["base_url"])
    else:
        chat = (getattr(router, "providers", None) or {}).get(name)
        base_url, api_key = getattr(chat, "base_url", None), getattr(chat, "api_key", None)
        if not (base_url and api_key):
            return None

    rerank_url = urljoin(str(base_url).rstrip("/") + "/", str(engine.get("rerank_path") or "reranks"))
    there, here = httpx.URL(rerank_url), httpx.URL(str(base_url))
    if (there.scheme, there.host, there.port) != (here.scheme, here.host, here.port):
        return None  # a grant names one host; the reranker may not be anywhere else

    def on_call(model: str, ok: bool, latency_ms: float, tokens: int) -> None:
        usage = {"prompt_tokens": tokens, "total_tokens": tokens} if tokens else None
        try:
            router.calls.record(provider=name, model=model, ok=ok, error_code=None if ok else "UNKNOWN",
                                latency_ms=latency_ms, usage=usage, mock=False, task_type=TASK_TYPE, capability=None)
            if ok:
                router.usage.record(name, model, usage)
        except Exception:  # noqa: BLE001 — bookkeeping never changes the call's outcome
            logging.getLogger(__name__).warning("model call log: could not record a retrieval call", exc_info=True)

    return OpenAICompatibleEmbedding(
        name=name, base_url=str(base_url), api_key=str(api_key),
        embedding_model=str(engine["embedding_model"]), dim=int(engine.get("embedding_dim") or 512),
        rerank_model=str(engine["rerank_model"]),
        rerank_url=rerank_url, self_hosted=self_hosted,
        timeout=float(cfg.get("timeout_seconds") or 10), on_call=on_call,
    )
