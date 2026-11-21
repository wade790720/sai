"""Start Sai's own retrieval server beside the runtime when its engine is on this computer.

The runtime calls `start` once its port is bound, and stops the child when it shuts down. The
child also watches the runtime's PID, so a runtime that crashes or is killed takes it along.
Nothing is started when the engine's base_url is not loopback (a hosted server is run by its
operator), when that port already answers with the same models (attach), when something else
holds the port, or when the server's Python is not installed. Then a granted turn fails to reach
the server and runs lexical with the reason unreachable, which the chat turn and the library show.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import httpx

from sai.models.embedding import OpenAICompatibleEmbedding
from sai.models.secrets import load_dotenv_once
from sai.paths import get_data_dir

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
SERVER = Path(__file__).resolve().parents[1] / "retrieval_server.py"
DEFAULT_PYTHON = Path(__file__).resolve().parents[2] / ".venv-retrieval" / (
    "Scripts/python.exe" if os.name == "nt" else "bin/python")

log = logging.getLogger(__name__)


def python_path() -> Optional[Path]:
    """SAI_RETRIEVAL_PYTHON (env, .env or .env.local), else .venv-retrieval in the repository."""
    load_dotenv_once()
    named = (os.environ.get("SAI_RETRIEVAL_PYTHON") or "").strip()
    path = Path(named) if named else DEFAULT_PYTHON
    return path if path.is_file() else None


def server_command(engine: OpenAICompatibleEmbedding, python: Path) -> list[str]:
    url = httpx.URL(engine.base_url)
    # -I: the script's folder (sai/) must not shadow the server's own imports.
    return [str(python), "-I", str(SERVER), "--host", url.host, "--port", str(url.port or 80),
            "--embed-model", engine.embedding_model, "--rerank-model", engine.rerank_model]


def probe(engine: OpenAICompatibleEmbedding) -> str:
    """free (connection refused), ours (the same models answer), or taken (anything else)."""
    url = httpx.URL(engine.base_url).copy_with(path="/health", query=None)
    try:
        resp = httpx.get(url, timeout=3, trust_env=False)  # loopback never goes through a proxy
        models = resp.json().get("models") if resp.status_code == 200 else None
    except httpx.ConnectError:
        return "free"
    except (httpx.HTTPError, ValueError, AttributeError):
        return "taken"
    return "ours" if models == {"embed": engine.embedding_model, "rerank": engine.rerank_model} else "taken"


def start(engine: Optional[OpenAICompatibleEmbedding]) -> Optional[subprocess.Popen]:
    """The child this runtime owns, or None when it starts nothing."""
    if engine is None or httpx.URL(engine.base_url).host not in LOOPBACK:
        return None
    state = probe(engine)
    if state == "ours":
        log.info("retrieval server: already running at %s", engine.base_url)
        return None
    if state == "taken":
        log.warning("retrieval server: %s answers but is not Sai's retrieval server; nothing started", engine.base_url)
        return None
    python = python_path()
    if python is None:
        log.warning("retrieval server: no Python for it (SAI_RETRIEVAL_PYTHON or %s); turns stay lexical", DEFAULT_PYTHON)
        return None
    logs = get_data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    try:
        with open(logs / "retrieval_server.log", "ab") as out:
            child = subprocess.Popen(
                [*server_command(engine, python), "--parent-pid", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except OSError:
        log.exception("retrieval server: could not start %s; turns stay lexical", python)
        return None
    log.info("retrieval server: started pid %s at %s (log %s)", child.pid, engine.base_url, out.name)
    return child


def stop(child: Optional[subprocess.Popen]) -> None:
    if child is None or child.poll() is not None:
        return
    child.terminate()  # the server keeps nothing; on Windows the venv launcher's job takes its child along
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=5)
