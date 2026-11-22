"""Sai's own embed + rerank server: OpenAI-compatible, loopback by default.

    <retrieval python> -I sai/retrieval_server.py --port 8091 \
        --embed-model Qwen/Qwen3-Embedding-0.6B --rerank-model Qwen/Qwen3-Reranker-0.6B

  GET  /health          {models {embed, rerank}, state loading|ready, device, dim (once ready)}
  POST /v1/embeddings   {model, input, dimensions?}
  POST /v1/reranks      {model, query, documents, top_n?}

It runs in its own Python (torch, sentence-transformers, fastapi, uvicorn; see
retrieval_server_requirements.txt), never inside Sai's runtime, and imports nothing from Sai.
It binds its port first and loads the models after, so a second start fails at once and a runtime
that asks /health meanwhile sees state loading; the two POST calls answer 503 until the models are
ready. Hugging Face downloads the weights into its cache (HF_HOME) on the first start only; later
starts read the cache with no network call. The weights never go in git. sai/runtime/retrieval_service.py starts it; scripts/run_local_retrieval.py runs it by hand.
"""

# No `from __future__ import annotations`: FastAPI must resolve the request models defined in main().
import argparse
import math
import os
import socket
import threading
import time
import traceback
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
        # Not os.kill(parent, 0): it succeeds on a dead parent nobody has reaped yet (a zombie), and on a
        # reused PID. A dead parent's child is reparented at once, so getppid() changes. The caller must
        # pass its own PID; it does (retrieval_service passes os.getpid()).
        if os.getppid() != parent:
            print(f"--parent-pid {parent} is not this server's parent ({os.getppid()}); exiting", flush=True)
        while os.getppid() == parent:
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
    try:
        sock = socket.create_server((args.host, args.port), family=socket.AF_INET6 if ":" in args.host else socket.AF_INET)
    except OSError as exc:
        raise SystemExit(f"port {args.port} is taken ({exc}); another retrieval server may be starting there")

    import uvicorn
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel

    ready: dict[str, Any] = {}

    def load_models() -> None:
        try:
            import torch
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
            ready.update(embedder=embedder, reranker=reranker, device=device,
                         dim=int(embedder.get_embedding_dimension()))
            print(f"models ready on {device} in {time.perf_counter() - started:.1f}s", flush=True)
        except BaseException:  # noqa: BLE001 — nothing can serve; a runtime that needs it starts it again
            traceback.print_exc()
            os._exit(1)

    def models() -> dict[str, Any]:
        if not ready:
            raise HTTPException(503, "models loading")
        return ready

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
        named = {"models": {"embed": args.embed_model, "rerank": args.rerank_model}}
        if not ready:
            return {**named, "state": "loading"}
        return {**named, "state": "ready", "device": ready["device"], "dim": ready["dim"]}

    @app.post("/v1/embeddings")
    def embeddings(req: EmbedReq) -> dict[str, Any]:
        texts = [req.input] if isinstance(req.input, str) else list(req.input)
        if not texts:
            raise HTTPException(400, "empty input")
        loaded = models()
        vectors = fit_dim(loaded["embedder"].encode(texts, normalize_embeddings=True).tolist(), req.dimensions or loaded["dim"])
        data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
        tokens = sum(max(1, len(t) // 2) for t in texts)
        return {"object": "list", "data": data, "model": req.model, "usage": {"total_tokens": tokens}}

    @app.post("/v1/reranks")
    def reranks(req: RerankReq) -> dict[str, Any]:
        reranker = models()["reranker"]
        if not req.documents:
            return {"results": [], "usage": {"total_tokens": 0}}
        raw = reranker.predict([[req.query, d] for d in req.documents])
        scored = sorted(((i, as_probability(s)) for i, s in enumerate(raw)), key=lambda x: -x[1])
        top_n = req.top_n if req.top_n is not None else len(scored)
        results = [{"index": i, "relevance_score": s} for i, s in scored[:top_n]]
        tokens = max(1, len(req.query) // 2) + sum(max(1, len(d) // 2) for d in req.documents)
        return {"results": results, "usage": {"total_tokens": tokens}}

    threading.Thread(target=load_models, name="load-models", daemon=True).start()
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])


if __name__ == "__main__":
    main()
