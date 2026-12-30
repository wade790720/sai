"""Start Sai's own retrieval server beside the runtime, only when a retrieval grant needs it.

The runtime starts the server at boot when this SAI_ROOT holds a usable retrieval grant, when a
person creates that grant, and when a granted turn finds nothing answering at the base_url (the
runtime that started it has exited, or it crashed). Each start goes through `ensure`, which asks
GET /health first: the same models answer or are loading, so it attaches (runtimes share one
server); something else answers, so it uses that and starts nothing; connection refused, so it
starts the server. The server binds its port before it loads the models, so a second runtime sees
it starting and starts no other. The child watches the PID of the runtime that started it and
exits with it. With no Python for the server, the same call installs one first
(retrieval_install), if the consent named the download.
Nothing is started for an engine on another host (its operator runs it).
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from sai.models.base import LOOPBACK, tls_context
from sai.models.embedding import OpenAICompatibleEmbedding
from sai.models.secrets import load_dotenv_once
from sai.paths import get_data_dir
from sai.runtime import retrieval_install
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

SERVER = Path(__file__).resolve().parents[1] / "retrieval_server.py"
DEFAULT_PYTHON = (
    Path(__file__).resolve().parents[2]
    / ".venv-retrieval"
    / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
)
#: A server that exits before it ever answered is started again at most once in this many seconds.
RESPAWN_SECONDS = 60.0
#: How long the first index build waits for the server: the first time downloads about 5 GB, hours on a slow connection.
READY_SECONDS = 6 * 3600.0
#: At a start, a server log larger than this is moved to retrieval_server.log.1 (one old log is kept).
LOG_BYTES = 5_000_000

log = logging.getLogger(__name__)


def given_python() -> Path | None:
    """The Python that a person provides: SAI_RETRIEVAL_PYTHON (env, .env or .env.local), else .venv-retrieval in the repository."""
    load_dotenv_once()
    named = (os.environ.get("SAI_RETRIEVAL_PYTHON") or "").strip()
    path = Path(named) if named else DEFAULT_PYTHON
    return path if path.is_file() else None


def python_path() -> Path | None:
    return given_python() or retrieval_install.installed_python()


def server_command(engine: OpenAICompatibleEmbedding, python: Path) -> list[str]:
    url = httpx.URL(engine.base_url)
    # -I: the script's folder (sai/) must not shadow the server's own imports.
    return [
        str(python),
        "-I",
        str(SERVER),
        "--host",
        url.host,
        "--port",
        str(url.port or 80),
        "--embed-model",
        engine.embedding_model,
        "--rerank-model",
        engine.rerank_model,
    ]


def probe(engine: OpenAICompatibleEmbedding) -> str:
    """free (connection refused), downloading or starting (the same models download or load), ours (they
    answer), slow (no answer within 3 s), or taken."""
    url = httpx.URL(engine.base_url).copy_with(path="/health", query=None)
    try:
        resp = httpx.get(
            url, timeout=httpx.Timeout(3, connect=0.5), trust_env=False, verify=tls_context(False)
        )  # loopback never goes through a proxy; a refused port costs ~2 s on Windows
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
    if state == "loading":
        return "downloading" if body.get("downloading") else "starting"
    return "ours"


#: A tokenizer the loader can read offline; any one of them is enough.
TOKENIZER_FILES = ("tokenizer.json", "tokenizer.model", "vocab.json", "vocab.txt")


def _real(file: Path) -> bool:
    """A file that resolves (a link to a blob that is there) and is not empty."""
    try:
        return file.is_file() and file.stat().st_size > 0
    except OSError:
        return False


def _loads_offline(snap: Path) -> bool:
    """Every file a sentence-transformers load with local_files_only needs is in this snapshot. When unsure, False:
    a switch then asks before the download instead of downloading without an ask (ADR-134 point 6)."""
    try:
        modules = json.loads((snap / "modules.json").read_text(encoding="utf-8"))
        index = snap / "model.safetensors.index.json"
        weights = set(json.loads(index.read_text(encoding="utf-8"))["weight_map"].values()) if index.exists() else None
        # A Normalize module keeps no files, so its folder is not in the snapshot.
        folders = [
            str(m["path"]) for m in modules if m.get("path") and not str(m.get("type", "")).endswith(".Normalize")
        ]
        filled = all((snap / f).is_dir() and any(_real(x) for x in (snap / f).iterdir()) for f in folders)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False
    whole = weights is not None or _real(snap / "model.safetensors") or _real(snap / "pytorch_model.bin")
    return (
        _real(snap / "config.json")
        and _real(snap / "tokenizer_config.json")
        and any(_real(snap / name) for name in TOKENIZER_FILES)
        and whole
        and all(_real(snap / name) for name in weights or ())
        and filled
    )


def weights_cached(model: str) -> bool:
    """The model is a local folder, or the snapshot its refs/main names in the Hugging Face cache holds every file an
    offline load needs, so the server's start downloads nothing for it (HF_HUB_CACHE, else HF_HOME/hub, else
    ~/.cache/huggingface/hub)."""
    if Path(model).is_dir():
        return True
    load_dotenv_once()
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    folder = Path(os.environ.get("HF_HUB_CACHE") or home / "hub") / f"models--{model.replace('/', '--')}"
    try:
        revision = (folder / "refs" / "main").read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return bool(revision) and _loads_offline(folder / "snapshots" / revision)


class RetrievalService:
    """The retrieval server as one runtime sees it: the child it started, if any."""

    def __init__(self, engine: OpenAICompatibleEmbedding) -> None:
        self.engine = engine
        self.installer = retrieval_install.Installer()
        #: Names what an install downloads. A grant records it when its consent text said so.
        self.download = retrieval_install.pins_digest()
        self.child: subprocess.Popen | None = None
        self._log_from = 0
        self._spawned_at: float | None = None
        self._stopped = False
        self._lock = threading.Lock()

    def ensure(
        self, wanted: Callable[[], bool] = lambda: True, may_install: Callable[[], bool] = lambda: True
    ) -> str | None:
        """Start the server when nothing answers at its port, or install its Python when there is none. None when
        it serves, when something else answers there, after stop(), or without consent; else unreachable (setup() says why).
        `wanted` is asked under the lock that cancel() takes, so a withdrawn consent starts nothing.
        `may_install` says whether that consent named the download."""
        with self._lock:
            if self._stopped or not wanted():
                return None
            state = probe(self.engine)
            alive = self.child is not None and self.child.poll() is None
            if state == "slow":
                state = "starting" if alive else "taken"
            if state == "ours":
                self._spawned_at = None
                return None
            if state == "taken":
                log.info(
                    "retrieval server: something else answers at %s; using it, starting nothing", self.engine.base_url
                )
                return None
            if state in ("starting", "downloading") or alive:
                return "unreachable"
            python = python_path()
            if python is None:
                if may_install():
                    self.installer.start()
                return "unreachable"
            if self._spawned_at is not None and time.monotonic() - self._spawned_at < RESPAWN_SECONDS:
                return "unreachable"
            self._spawned_at = time.monotonic()
            self.child = self._spawn(python)
            return "unreachable"

    def setup(self) -> dict[str, str]:
        """How far the server is from answering: {state, step?, reason?, log?}. state is absent (no Python for it),
        installing, downloading (the models), starting, failed, or ready (it answers, or starts when a turn needs it)."""
        state = probe(self.engine)
        if state in ("ours", "taken"):
            return {"state": "ready"}
        if state in ("starting", "downloading"):
            return {"state": state}
        if python_path() is None:
            if self.installer.failure:
                return {
                    "state": "failed",
                    "reason": self.installer.failure,
                    "log": str(retrieval_install.home() / "install.log"),
                }
            step = self.installer.step()
            return {"state": "installing", "step": step} if step else {"state": "absent"}
        if self.child is not None and self.child.poll() is None:
            return {"state": "starting"}
        if self._crashed():
            path = get_data_dir() / "logs" / "retrieval_server.log"
            try:
                with open(path, "rb") as out:
                    out.seek(self._log_from)
                    said = out.read().decode("utf-8", "replace")
            except OSError:
                said = ""
            return {"state": "failed", "reason": retrieval_install.reason_in(said), "log": str(path)}
        return {"state": "ready"}

    def has_weights(self) -> bool:
        """Both models are on this computer: a switch to this engine downloads no weights (ADR-134 point 6)."""
        return weights_cached(self.engine.embedding_model) and weights_cached(self.engine.rerank_model)

    def answers(self) -> bool:
        return probe(self.engine) == "ours"

    def _crashed(self) -> bool:
        """The last start ended before ensure() saw the server answer, and not because another runtime's server has the port."""
        return (
            self._spawned_at is not None
            and (self.child is None or self.child.poll() is not None)
            and probe(self.engine) == "free"
        )

    def ready(
        self,
        timeout: float = READY_SECONDS,
        wanted: Callable[[], bool] = lambda: True,
        may_install: Callable[[], bool] = lambda: True,
    ) -> bool:
        """ensure(), then wait while its Python installs and its models download and load. False when that failed
        or needs a consent that names the download."""
        deadline = time.monotonic() + timeout
        while self.ensure(wanted, may_install) == "unreachable":
            if time.monotonic() > deadline or self.installer.failure or self._crashed():
                return False
            if not may_install() and self.setup()["state"] == "absent":
                return False
            time.sleep(1)
        return not self._stopped and wanted()

    def retry(self) -> None:
        """Forget the last failure, so the next ensure() tries again at once. After a crash that a damaged
        environment or another graphics card can explain, it checks the Python that Sai installed first."""
        with self._lock:
            self.installer.failure = None
            if self._crashed():
                if given_python() is None and self.setup().get("reason") in ("stopped", "gpu"):
                    retrieval_install.doubt()
                self._spawned_at = None

    def cancel(self) -> None:
        """The consent is withdrawn: end an install, a model download or a start. A server that answers stays."""
        with self._lock:
            self.installer.cancel()
            if self.child is not None and self.child.poll() is None and probe(self.engine) != "ours":
                self._end(self.child)
                self._spawned_at = None

    def _spawn(self, python: Path) -> subprocess.Popen | None:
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
                self._log_from = out.tell()
                child = subprocess.Popen(
                    [*server_command(self.engine, python), "--parent-pid", str(os.getpid())],
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                )
        except OSError:
            log.exception("retrieval server: could not start %s; turns stay lexical", python)
            return None
        log.info("retrieval server: started pid %s at %s (log %s)", child.pid, self.engine.base_url, out.name)
        return child

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self.installer.cancel()
            if self.child is not None and self.child.poll() is None:
                self._end(self.child)

    @staticmethod
    def _end(child: subprocess.Popen) -> None:
        child.terminate()  # the server keeps nothing; on Windows the venv launcher's job takes its child along
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def local(engine: Any) -> RetrievalService | None:
    """The service for an engine on this computer; None for none or a hosted one (its operator runs it)."""
    base_url = getattr(engine, "base_url", None)
    return RetrievalService(engine) if base_url and httpx.URL(base_url).host in LOOPBACK else None


def prepare(retriever: Any, workspace_id: str = DEFAULT_WORKSPACE_ID) -> None:
    """In the background: make the server answer (install, download, start), then embed the entries of 關於你
    and what the index lacks."""
    service = getattr(retriever, "service", None)

    def run() -> None:
        if service is None or service.ready(wanted=retriever.consented, may_install=retriever.may_install):
            retriever.warm()
            retriever.build(workspace_id)

    threading.Thread(target=run, name="retrieval-server", daemon=True).start()


def on_boot(retriever: Any, workspace_id: str = DEFAULT_WORKSPACE_ID) -> RetrievalService | None:
    """The runtime's service, prepared only when this SAI_ROOT holds a usable retrieval grant. It also finishes a
    setup that the last shutdown cut short."""
    service = getattr(retriever, "service", None)
    if service is not None and retriever.consented():
        prepare(retriever, workspace_id)
    return service
