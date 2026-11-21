"""Sai's own embed + rerank server: OpenAI-compatible, loopback by default.

    <retrieval python> -I sai/retrieval_server.py --port 8091 \
        --embed-model Qwen/Qwen3-Embedding-0.6B --rerank-model Qwen/Qwen3-Reranker-0.6B

  GET  /health          {models {embed, rerank}, device, dim}
  POST /v1/embeddings   {model, input, dimensions?}
  POST /v1/reranks      {model, query, documents, top_n?}

It runs in its own Python (torch, sentence-transformers, fastapi, uvicorn; see
retrieval_server_requirements.txt), never inside Sai's runtime, and imports nothing from Sai.
Hugging Face downloads the weights into its cache (HF_HOME) on the first start only; later starts
read the cache with no network call. The weights never go in git. sai/runtime/retrieval_service.py starts it; scripts/run_local_retrieval.py runs it by hand.
"""

# No `from __future__ import annotations`: FastAPI must resolve the request models defined in main().
import argparse
import math
import os
import threading
import time
from typing import Any


def as_probability(score: float) -> float:
    """A reranker logit (Qwen3-Reranker) through a sigmoid, so Sai's 0..1 relevance floor applies."""
    score = float(score)
    if 0.0 <= score <= 1.0:
        return score
    return 1.0 / (1.0 + math.exp(-score))


def fit_dim(vectors: list[list[float]], dim: int) -> list[list[float]]:
    """Cut or zero-pad each vector to the dimension the caller asked for."""
    return [v[:dim] + [0.0] * (dim - len(v)) for v in vectors]


def _exit_with(parent: int) -> None:
    """Exit once the parent process ends, even by a crash or a kill. Not by reading stdin: on
    Windows a pending read on a pipe blocks every other call on that handle, and the imports hang."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE; fails once the PID is gone
        if handle:
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
    else:
        while True:
            try:
                os.kill(parent, 0)
            except ProcessLookupError:
                break
            time.sleep(2)
    os._exit(0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--embed-model", required=True)
    parser.add_argument("--rerank-model", required=True)
    parser.add_argument("--device", default=None, help="cuda or cpu (default: cuda when available)")
    parser.add_argument("--parent-pid", type=int, default=None, help="exit when this process ends")
    args = parser.parse_args()
    if args.parent_pid:
        threading.Thread(target=_exit_with, args=(args.parent_pid,), daemon=True).start()

    import torch
    import uvicorn
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel
    from sentence_transformers import CrossEncoder, SentenceTransformer

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")

    def load(kind: Any, name: str) -> Any:
        # From the cache with no network call; only a model not there yet is downloaded.
        try:
            return kind(name, device=device, local_files_only=True)
        except OSError:
            print(f"downloading {name} into the Hugging Face cache (first start)", flush=True)
            return kind(name, device=device)

    started = time.perf_counter()
    embedder, reranker = load(SentenceTransformer, args.embed_model), load(CrossEncoder, args.rerank_model)
    print(f"models ready on {device} in {time.perf_counter() - started:.1f}s", flush=True)
    native_dim = int(embedder.get_embedding_dimension())

    class EmbedReq(BaseModel):
        model: str
        input: str | list[str]
        dimensions: int | None = None
        encoding_format: str | None = None

    class RerankReq(BaseModel):
        model: str
        query: str
        documents: list[str]
        top_n: int | None = None

    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"models": {"embed": args.embed_model, "rerank": args.rerank_model}, "device": device, "dim": native_dim}

    @app.post("/v1/embeddings")
    def embeddings(req: EmbedReq) -> dict[str, Any]:
        texts = [req.input] if isinstance(req.input, str) else list(req.input)
        if not texts:
            raise HTTPException(400, "empty input")
        vectors = fit_dim(embedder.encode(texts, normalize_embeddings=True).tolist(), req.dimensions or native_dim)
        data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
        tokens = sum(max(1, len(t) // 2) for t in texts)
        return {"object": "list", "data": data, "model": req.model, "usage": {"total_tokens": tokens}}

    @app.post("/v1/reranks")
    def reranks(req: RerankReq) -> dict[str, Any]:
        if not req.documents:
            return {"results": [], "usage": {"total_tokens": 0}}
        raw = reranker.predict([[req.query, d] for d in req.documents])
        scored = sorted(((i, as_probability(s)) for i, s in enumerate(raw)), key=lambda x: -x[1])
        top_n = req.top_n if req.top_n is not None else len(scored)
        results = [{"index": i, "relevance_score": s} for i, s in scored[:top_n]]
        tokens = max(1, len(req.query) // 2) + sum(max(1, len(d) // 2) for d in req.documents)
        return {"results": results, "usage": {"total_tokens": tokens}}

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
