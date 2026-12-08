"""Run Sai's own embed + rerank server by hand, where the retrieval engine `local_retrieval` expects it.

    python scripts/run_local_retrieval.py
    python scripts/run_local_retrieval.py --check     # ask the running server for one vector and one rank

The runtime starts this server by itself (sai/runtime/retrieval_service.py); this script is for
running it alone, in a terminal, with its log on screen. The server is sai/retrieval_server.py, an
OpenAI-compatible FastAPI app (POST /v1/embeddings, POST /v1/reranks) serving the models that
config/models.yaml names, with the reranker's logit put through a sigmoid so RELEVANCE_MIN (0.5)
applies. It needs torch, sentence-transformers, fastapi and uvicorn, which Sai itself does not, so
it runs in its own virtualenv (sai/retrieval_server_requirements.txt); Hugging Face downloads the
weights into its cache on the first start, and they never go in git.

SAI_RETRIEVAL_BASE_URL   where Sai sends retrieval calls; host and port come from it
                         (default http://127.0.0.1:8091/v1, the same as config/models.yaml)
SAI_RETRIEVAL_PYTHON     the server's interpreter (default .venv-retrieval in the repository, then the one Sai installed)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def engine():
    os.environ["SAI_ROOT"] = tempfile.mkdtemp(prefix="sai-retrieval-")
    import yaml

    from sai.models import embedding
    from sai.models.routing import ModelRouter

    config = yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))
    found = embedding.from_router(ModelRouter(config=config))
    if found is None:
        raise SystemExit("config/models.yaml retrieval does not pick Sai's own server (SAI_RETRIEVAL_PROVIDER?)")
    return found


def check() -> int:
    """One embed and one rerank through Sai's own adapter, so the answer shape Sai reads is what is checked."""
    embedder = engine()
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
    from sai.runtime import retrieval_service

    python = retrieval_service.python_path()
    if python is None:
        raise SystemExit("no Python for the server. Turn on 用語意找資料 in Sai's library, which installs one, or set SAI_RETRIEVAL_PYTHON in .env.local "
                         "to a python.exe that has sai/retrieval_server_requirements.txt installed (desktop/README.md)")
    command = retrieval_service.server_command(engine(), python)
    print("starting:", " ".join(command), flush=True)
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
