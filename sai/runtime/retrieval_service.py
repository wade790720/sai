"""Start Sai's own retrieval server beside the runtime, only when a retrieval grant needs it.

The runtime starts the server at boot when this SAI_ROOT holds a usable retrieval grant, when a
person creates that grant, and when a granted turn finds nothing answering at the base_url (the
runtime that started it has exited, or it crashed). Each start goes through `ensure`, which asks
GET /health first: the same models answer or are loading, so it attaches (runtimes share one
server); something else answers, so it uses that and starts nothing; connection refused, so it
starts the server. The server binds its port before it loads the models, so a second runtime sees
it starting and starts no other. The child watches the PID of the runtime that started it and
exits with it. Nothing is started for an engine on another host (its operator runs it).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from sai.models.embedding import OpenAICompatibleEmbedding
from sai.models.secrets import load_dotenv_once
from sai.paths import get_data_dir

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
SERVER = Path(__file__).resolve().parents[1] / "retrieval_server.py"
DEFAULT_PYTHON = Path(__file__).resolve().parents[2] / ".venv-retrieval" / (
    "Scripts/python.exe" if os.name == "nt" else "bin/python")
#: A server that exits before it ever answered is started again at most once in this many seconds.
RESPAWN_SECONDS = 60.0
#: How long the first index build waits for the server: the first start downloads about 2.4 GB.
READY_SECONDS = 1800.0
#: At a start, a server log larger than this is moved to retrieval_server.log.1 (one old log is kept).
LOG_BYTES = 5_000_000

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
    """free (connection refused), starting (the same models are loading), ours (they answer), slow (no
    answer within 3 s), or taken."""
    url = httpx.URL(engine.base_url).copy_with(path="/health", query=None)
    try:
        resp = httpx.get(url, timeout=httpx.Timeout(3, connect=0.5), trust_env=False)  # loopback never goes through a proxy; a refused port costs ~2 s on Windows
        body = resp.json() if resp.status_code == 200 else {}
        models, state = body.get("models"), body.get("state")
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "free"
    except httpx.TimeoutException:
        return "slow"
    except (httpx.HTTPError, ValueError, AttributeError):
        return "taken"
    if models != {"embed": engine.embedding_model, "rerank": engine.rerank_model}:
        return "taken"
    return "starting" if state == "loading" else "ours"


class RetrievalService:
    """The retrieval server as one runtime sees it: the child it started, if any."""

    def __init__(self, engine: OpenAICompatibleEmbedding) -> None:
        self.engine = engine
        self.child: Optional[subprocess.Popen] = None
        self._spawned_at: Optional[float] = None
        self._stopped = False  # set by stop(): a first-build wait still running must not start a new child
        self._lock = threading.Lock()  # two failing turns must not start two servers

    def ensure(self) -> Optional[str]:
        """Start the server when nothing answers at its port. None when it serves, when something
        else answers there, or after stop(); unreachable while it starts; not_installed when no Python can run it."""
        with self._lock:
            if self._stopped:
                return None
            state = probe(self.engine)
            alive = self.child is not None and self.child.poll() is None
            if state == "slow":
                state = "starting" if alive else "taken"  # its own child answers slowly while it loads
            if state == "ours":
                self._spawned_at = None  # it served: losing it later is no crash loop, so start it again at once
                return None
            if state == "taken":
                log.info("retrieval server: something else answers at %s; using it, starting nothing", self.engine.base_url)
                return None
            if state == "starting" or alive:
                return "unreachable"
            python = python_path()
            if python is None:
                log.warning("retrieval server: not installed (no SAI_RETRIEVAL_PYTHON and no %s); turns stay lexical",
                            DEFAULT_PYTHON)
                return "not_installed"
            if self._spawned_at is not None and time.monotonic() - self._spawned_at < RESPAWN_SECONDS:
                return "unreachable"
            self._spawned_at = time.monotonic()
            self.child = self._spawn(python)
            return "unreachable"

    def missing(self) -> bool:
        """Nothing can serve here: no Python for the server, and nothing answers at its port."""
        return python_path() is None and probe(self.engine) == "free"

    def ready(self, timeout: float = READY_SECONDS) -> None:
        """ensure(), then wait while the server starts (its models load, or download on the first start)."""
        deadline = time.monotonic() + timeout
        while self.ensure() == "unreachable" and time.monotonic() < deadline:
            time.sleep(1)

    def _spawn(self, python: Path) -> Optional[subprocess.Popen]:
        logs = get_data_dir() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        path = logs / "retrieval_server.log"
        try:
            if path.stat().st_size > LOG_BYTES:
                os.replace(path, logs / "retrieval_server.log.1")
        except OSError:
            pass  # no log yet, or another process still holds it open: keep appending
        try:
            with open(path, "ab") as out:
                child = subprocess.Popen(
                    [*server_command(self.engine, python), "--parent-pid", str(os.getpid())], stdin=subprocess.DEVNULL,
                    stdout=out, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        except OSError:
            log.exception("retrieval server: could not start %s; turns stay lexical", python)
            return None
        log.info("retrieval server: started pid %s at %s (log %s)", child.pid, self.engine.base_url, out.name)
        return child

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            child = self.child
        if child is None or child.poll() is not None:
            return
        child.terminate()  # the server keeps nothing; on Windows the venv launcher's job takes its child along
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def local(engine: Any) -> Optional[RetrievalService]:
    """The service for an engine on this computer; None for none or a hosted one (its operator runs it)."""
    base_url = getattr(engine, "base_url", None)
    return RetrievalService(engine) if base_url and httpx.URL(base_url).host in LOOPBACK else None


def on_boot(retriever: Any) -> Optional[RetrievalService]:
    """The runtime's service, started in the background only when this SAI_ROOT holds a usable retrieval grant."""
    service = getattr(retriever, "service", None)
    if service is not None and retriever.permit(0) is None:
        # ready, not ensure: once it answers, a crash in its first minute is started again at once.
        threading.Thread(target=service.ready, name="retrieval-server", daemon=True).start()
    return service
