"""Sai's own embed + rerank server: OpenAI-compatible, loopback by default.

    <retrieval python> -I sai/retrieval_server.py --port 8091 \
        --embed-model Qwen/Qwen3-Embedding-0.6B --rerank-model Qwen/Qwen3-Reranker-0.6B

  GET  /health          {models {embed, rerank}, state loading|ready, downloading (while loading), device, dim (once ready)}
  POST /v1/embeddings   {model, input, dimensions?}; the answer adds fingerprint, which names the embedding model's files
  POST /v1/reranks      {model, query, documents, top_n?}

It runs in its own Python (torch, sentence-transformers, fastapi, uvicorn; see
retrieval_server_requirements.txt), never inside Sai's runtime, and imports nothing from Sai.
It binds its port first and loads the models after, so a second start fails at once and a runtime
that asks /health meanwhile sees state loading; the two POST calls answer 503 until the models are
ready. Hugging Face downloads the weights into its cache (HF_HOME) on the first start only; later
starts read the cache with no network call, unless a model no longer loads from it
or one of its large files is damaged. The weights never go in git. sai/runtime/retrieval_service.py starts it; scripts/run_local_retrieval.py runs it by hand.
"""

# No `from __future__ import annotations`: FastAPI must resolve the request models defined in main().
import argparse
import hashlib
import os
import socket
import threading
import time
import traceback
from contextlib import suppress
from pathlib import Path
from typing import Any

#: Twenty Chinese passages of 1,200 characters in sentence-transformers' default batch of 32 overflow an 8 GB card and take minutes;
#: in fours they take 4 s and 3.2 GB.
BATCH = 4
#: sha256 of the large files of the default models, by commit. A cache with symlinks names it in the link; one without
#: (Windows without Developer Mode) has it nowhere.
CHECKSUMS = {
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/model.safetensors": "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/tokenizer.json": "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
    "e61197ed45024b0ed8a2d74b80b4d909f1255473/model.safetensors": "27cd75a405b9c1b46b59abfd88aaa209e6fed2a1972cde9b70e7659537c5e65b",
    "e61197ed45024b0ed8a2d74b80b4d909f1255473/tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
}


def fit_dim(vectors: list[list[float]], dim: int) -> list[list[float]]:
    return [v[:dim] + [0.0] * (dim - len(v)) for v in vectors]


def _sha256(file: Path) -> str:
    digest = hashlib.sha256()
    with open(file, "rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot(name: str) -> Path | None:
    """The model's revision folder in the Hugging Face cache; None for a local folder or a model not in the cache."""
    from huggingface_hub import try_to_load_from_cache

    config = None if os.path.isdir(name) else try_to_load_from_cache(name, "config.json")
    return Path(config).parent if isinstance(config, str) else None


def fingerprint(name: str) -> str:
    """sha256 over the path and content of every file of the cached model. Other or damaged files, small ones
    included, give another fingerprint, and Sai embeds the vectors they made again. A symlink is named by its
    target's hash, so only a cache without symlinks is read; "" when the model is not in the cache."""
    folder = _snapshot(name)
    if folder is None:
        return ""
    digest = hashlib.sha256()
    for file in sorted(p for p in folder.rglob("*") if p.is_file()):
        try:
            named = os.path.basename(os.readlink(file)) if file.is_symlink() else _sha256(file)
        except OSError:
            named = "unreadable"
        digest.update(f"{file.relative_to(folder).as_posix()} {named}\n".encode())
    return digest.hexdigest()


def damaged(name: str) -> bool:
    """Whether a large file of the cached model differs from its checksum. Damaged weights can load and give useless
    vectors. No network call; 2.2 s for both default models. A file with no known checksum passes."""
    folder = _snapshot(name)
    for file in folder.iterdir() if folder else ():
        expected = os.path.basename(os.readlink(file)) if file.is_symlink() else CHECKSUMS.get(f"{file.parent.name}/{file.name}", "")
        if len(expected) != 64:  # small files are named by their git hash
            continue
        try:
            if _sha256(file) != expected:
                return True
        except OSError:
            continue
    return False


def repair(name: str) -> str | None:
    """Download the damaged files of a cached model again. The revision the cache holds, or None when the load must
    ask the hub for the current one. Hugging Face itself never checks a file that is already there."""
    from huggingface_hub import errors, hf_hub_download, verify_repo_checksums

    try:
        found = verify_repo_checksums(name, revision="main")
    except (ValueError, errors.HfHubHTTPError):  # not in the cache, or the hub no longer has the cached revision
        return None
    for file in found.mismatches:
        print(f"{name}: {file['path']} is damaged, downloading it again", flush=True)
        hf_hub_download(name, file["path"], revision=found.revision, force_download=True)
    return found.revision or None  # a power loss can leave refs/main empty


def load_models(embed: str, rerank: str, device: str | None, downloading: threading.Event) -> dict[str, Any]:
    """Both models, after one embedding and one ranking worked: a card that torch has no kernels for loads them and fails later."""
    import torch
    from sentence_transformers import CrossEncoder, SentenceTransformer

    device = device or ("cuda" if torch.cuda.is_available() else "cpu")

    # The weights are bfloat16, which most desktop CPUs emulate: float32 ranked 3 to 5 times faster on an i9-12900KF.
    options = {"device": device, **({"model_kwargs": {"dtype": torch.float32}} if device == "cpu" else {})}

    def load(kind: Any, name: str) -> Any:
        try:
            if not damaged(name):
                return kind(name, local_files_only=True, **options)
        except torch.OutOfMemoryError:
            raise
        except Exception as exc:  # not only OSError: a download cut short can leave a snapshot that fails in other ways
            print(f"cached {name} did not load ({type(exc).__name__})", flush=True)
        print(f"downloading what the Hugging Face cache lacks of {name}", flush=True)
        downloading.set()
        model = kind(name, revision=repair(name), **options)
        if damaged(name):  # the hub refused the repair, and the load fell back to the same files
            raise RuntimeError(f"the files of {name} in the Hugging Face cache are damaged, and the hub did not replace them")
        downloading.clear()
        return model

    embedder, reranker = load(SentenceTransformer, embed), load(CrossEncoder, rerank)
    embedder.encode(["熱堆肥"], batch_size=BATCH, normalize_embeddings=True)
    reranker.predict([["熱堆肥", "堆肥每三天翻一次。"]], batch_size=BATCH)
    return {
        "embedder": embedder,
        "reranker": reranker,
        "device": device,
        "dim": int(embedder.get_embedding_dimension()),
        "fingerprint": fingerprint(embed),
    }


def _exit_with(parent: int) -> None:
    """Exit once the parent process ends, even by a crash or a kill. Not by reading stdin: on
    Windows a pending read on a pipe blocks every other call on that handle, and the imports hang."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, parent)
        if handle:
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
    else:
        # Not os.kill(parent, 0): it succeeds on a dead parent nobody has reaped yet (a zombie), and on a
        # reused PID. A dead parent's child is reparented at once, so getppid() changes.
        if os.getppid() != parent:
            with suppress(OSError):  # the reader of stdout can be the parent that is gone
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
    downloading = threading.Event()

    def prepare() -> None:
        try:
            started = time.perf_counter()
            ready.update(load_models(args.embed_model, args.rerank_model, args.device, downloading))
            print(f"models ready on {ready['device']} in {time.perf_counter() - started:.1f}s", flush=True)
        except BaseException:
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
            return {**named, "state": "loading", "downloading": downloading.is_set()}
        return {**named, "state": "ready", "device": ready["device"], "dim": ready["dim"]}

    @app.post("/v1/embeddings")
    def embeddings(req: EmbedReq) -> dict[str, Any]:
        texts = [req.input] if isinstance(req.input, str) else list(req.input)
        if not texts:
            raise HTTPException(400, "empty input")
        loaded = models()
        vectors = fit_dim(loaded["embedder"].encode(texts, batch_size=BATCH, normalize_embeddings=True).tolist(), req.dimensions or loaded["dim"])
        data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
        tokens = sum(max(1, len(t) // 2) for t in texts)
        return {
            "object": "list",
            "data": data,
            "model": req.model,
            "fingerprint": loaded["fingerprint"],
            "usage": {"total_tokens": tokens},
        }

    @app.post("/v1/reranks")
    def reranks(req: RerankReq) -> dict[str, Any]:
        reranker = models()["reranker"]
        if not req.documents:
            return {"results": [], "usage": {"total_tokens": 0}}
        from torch.nn import Sigmoid  # here, not at the top: the import takes seconds, and /health answers before it

        # Named here, it replaces the activation in the model's files: Identity for Qwen3-Reranker, so its scores are logits.
        scores = reranker.predict([[req.query, d] for d in req.documents], batch_size=BATCH, activation_fn=Sigmoid())
        scored = sorted(((i, float(s)) for i, s in enumerate(scores)), key=lambda x: -x[1])
        top_n = req.top_n if req.top_n is not None else len(scored)
        results = [{"index": i, "relevance_score": s} for i, s in scored[:top_n]]
        tokens = max(1, len(req.query) // 2) + sum(max(1, len(d) // 2) for d in req.documents)
        return {"results": results, "usage": {"total_tokens": tokens}}

    threading.Thread(target=prepare, name="load-models", daemon=True).start()
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])


if __name__ == "__main__":
    main()
