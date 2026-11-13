"""Start Sai's own embed + rerank server where the retrieval engine `local_retrieval` expects it.

    python scripts/run_local_retrieval.py
    python scripts/run_local_retrieval.py --check     # ask the running server for one vector and one rank

The server is an OpenAI-compatible FastAPI app (POST /v1/embeddings, POST /v1/reranks) serving
Qwen3-Embedding-0.6B and Qwen3-Reranker-0.6B, with the reranker's logit put through a sigmoid
so RELEVANCE_MIN (0.5) applies. It needs torch, sentence-transformers, fastapi and uvicorn, which
Sai itself does not, so it lives in its own folder with its own virtualenv; the model weights are
downloaded there by Hugging Face and never go in git.

SAI_RETRIEVAL_BASE_URL   where Sai sends retrieval calls; host and port come from it
                         (default http://127.0.0.1:8091/v1, the same as config/models.yaml)
SAI_RETRIEVAL_SERVER     the server script (default ../Sai-local-retrieval-spike/openai_compat_retrieval_server.py)
SAI_RETRIEVAL_PYTHON     its interpreter (default the .venv beside the script, else this Python)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE_URL = "http://127.0.0.1:8091/v1"
DEFAULT_SERVER = ROOT.parent / "Sai-local-retrieval-spike" / "openai_compat_retrieval_server.py"


def base_url() -> str:
    return (os.environ.get("SAI_RETRIEVAL_BASE_URL") or "").strip() or DEFAULT_BASE_URL


def server_command() -> list[str]:
    script = Path(os.environ.get("SAI_RETRIEVAL_SERVER") or DEFAULT_SERVER)
    if not script.is_file():
        raise SystemExit(f"no retrieval server at {script}; set SAI_RETRIEVAL_SERVER")
    venv = script.parent / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = os.environ.get("SAI_RETRIEVAL_PYTHON") or (str(venv) if venv.is_file() else sys.executable)
    url = urlparse(base_url())
    return [python, str(script), "--pair", "qwen", "--host", url.hostname or "127.0.0.1", "--port", str(url.port or 8091)]


def check() -> int:
    """One embed and one rerank through Sai's own adapter, so the answer shape Sai reads is what is checked."""
    sys.path.insert(0, str(ROOT))
    os.environ["SAI_ROOT"] = tempfile.mkdtemp(prefix="sai-retrieval-check-")  # the router's logs, never data/
    import yaml

    from sai.models import embedding
    from sai.models.routing import ModelRouter

    config = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    embedder = embedding.from_router(ModelRouter(config=config))
    if embedder is None or not embedder.self_hosted:
        raise SystemExit("config/models.yaml retrieval does not pick Sai's own server (SAI_RETRIEVAL_PROVIDER?)")
    vectors = embedder.embed(["熱堆肥多久翻一次？"]).vectors
    ranked = embedder.rerank("熱堆肥多久翻一次？", ["堆肥每三天翻一次。", "跑鞋每 600 公里換一雙。"]).scores
    print(f"{embedder.name} at {embedder.base_url}: dim {len(vectors[0])}, rerank {ranked}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="check a running server instead of starting one")
    args = parser.parse_args()
    if args.check:
        return check()
    command = server_command()
    print("starting:", " ".join(command), flush=True)
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
