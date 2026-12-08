"""Build the Python environment of Sai's own retrieval server, once a person has consented to retrieval.

It lives in ~/.sai/retrieval (SAI_RETRIEVAL_HOME moves it): outside the checkout, so an update keeps it, and
shared by every runtime of this user. Sai's own interpreter builds it with venv and pip.

  env/           the virtualenv
  installed.json written last; without it, or with other pins in it, env/ does not count
  install.log    pip's output, and the lock: one process tree at a time holds it open
  step           the step of the running install, for another runtime to show
  pip-cache/, tmp/  kept after a failure so a retry downloads less, deleted after a success
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO, Optional

REQUIREMENTS = Path(__file__).resolve().parents[1] / "retrieval_server_requirements.txt"
#: The Python versions that the pinned torch has wheels for.
PYTHONS = ((3, 10), (3, 13))
#: pip before 23.1 cannot cache the 2.5 GB torch wheel, and before 25.2 it does not resume a broken download.
PIP = "pip==26.3"
PYPI = "https://pypi.org/simple"
TORCH_INDEX = "https://download.pytorch.org/whl/"
#: Free space to start an install. Measured for cu124: 7.5 GB at the peak; 7 GB stay, the 2.4 GB of models included.
FREE_GB = {"cu124": 10, "cpu": 5}
#: The server peaks at 3.2 GB of graphics memory. With a smaller card it runs on the CPU.
GPU_MIN_MB = 3900
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

#: What a failed step printed, and the reason the person sees. The first match wins.
REASONS = (
    ("disk_full", ("no space left on device", "errno 28", "winerror 112", "not enough space", "os error 112")),
    ("vc_redist", ("visual c++ redistributable",)),
    ("no_network", ("connection broken", "newconnectionerror", "max retries exceeded", "getaddrinfo failed",
                    "name resolution", "couldn't connect", "connecterror", "connecttimeout", "readtimeout",
                    "read timed out", "failed to establish a new connection", "cannot send a request")),
    ("python", ("no matching distribution found", "ensurepip is not available", "no module named venv")),
)

log = logging.getLogger(__name__)


def reason_in(output: str) -> str:
    low = output.lower()
    return next((reason for reason, signs in REASONS if any(s in low for s in signs)), "stopped")


def home() -> Path:
    named = (os.environ.get("SAI_RETRIEVAL_HOME") or "").strip()
    return Path(named).expanduser().resolve() if named else Path.home() / ".sai" / "retrieval"


def _pins() -> list[str]:
    lines = (line.strip() for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _pins_digest() -> str:
    return hashlib.sha256("\n".join(_pins()).encode()).hexdigest()


def _env_python() -> Path:
    return home() / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def installed_python() -> Optional[Path]:
    """The environment's Python, or None when it is absent, half built, built for other pins, or its base Python is gone."""
    try:
        mark = json.loads((home() / "installed.json").read_text(encoding="utf-8"))
        ok = mark["v"] == 1 and mark["pins"] == _pins_digest() and Path(mark["base"]).is_file()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return _env_python() if ok and _env_python().is_file() else None


def accelerator() -> str:
    """cu124 with an NVIDIA card that holds both models, else cpu."""
    smi = shutil.which("nvidia-smi")
    if smi is None:
        return "cpu"
    try:
        out = subprocess.run([smi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=20, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        memory = [int(line) for line in out.stdout.split()] if out.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return "cpu"
    return "cu124" if memory and memory[0] >= GPU_MIN_MB else "cpu"


def commands(wheels: str) -> list[tuple[str, list[str]]]:
    """(step, command) in order. --isolated and PIP_CONFIG_FILE keep another index in a pip.ini out of it;
    only torch comes from PyTorch's index, and nothing is built from source."""
    python = str(_env_python())
    pip = [python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input",
           "--cache-dir", str(home() / "pip-cache"), "install", "--progress-bar", "off", "--only-binary", ":all:"]
    torch = next(pin for pin in _pins() if pin.startswith("torch=="))
    return [
        ("environment", [sys.executable, "-I", "-m", "venv", "--clear", str(home() / "env")]),
        ("environment", [*pip, "--index-url", PYPI, PIP]),
        ("torch", [*pip, "--index-url", TORCH_INDEX + wheels, "--no-deps", torch]),
        ("packages", [*pip, "--index-url", PYPI, "-r", str(REQUIREMENTS)]),
        ("packages", [python, "-I", "-c", "import torch, sentence_transformers, fastapi, uvicorn"]),
    ]


def _lock() -> Optional[IO[bytes]]:
    """install.log, open and locked, or None while another install holds it. Each step inherits it as its
    output, so a pip that outlives a killed runtime still holds the lock and nobody builds over it."""
    home().mkdir(parents=True, exist_ok=True)
    path = home() / "install.log"
    if sys.platform == "win32":
        import _winapi
        import msvcrt

        # A byte-range lock (sai.file_lock) belongs to one process on Windows; share mode 0 follows the handle.
        try:
            handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ | _winapi.GENERIC_WRITE, 0, 0, 4, 0, 0)  # OPEN_ALWAYS
        except OSError as exc:
            if exc.winerror == 32:  # sharing violation
                return None
            raise
        return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY), "r+b", buffering=0)
    import fcntl

    out = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o644), "r+b", buffering=0)
    try:
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        out.close()
        return None
    return out


class Installer:
    """The install as one runtime sees it. A failure stays until a person retries, so no chat turn starts a download again."""

    def __init__(self) -> None:
        self.failure: Optional[str] = None
        self._step = "environment"
        self._thread: Optional[threading.Thread] = None
        self._child: Optional[subprocess.Popen] = None
        self._cancel = threading.Event()
        self._guard = threading.Lock()

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def step(self) -> Optional[str]:
        """The step of the install that runs now, in this runtime or in another one; None when none runs."""
        if self.running():
            return self._step
        if not (home() / "install.log").is_file():
            return None
        try:
            out = _lock()
            if out is not None:
                out.close()
                return None
            return (home() / "step").read_text(encoding="utf-8") or "environment"
        except OSError:
            return "environment"

    def start(self) -> None:
        """Install in the background, unless an install runs, the last one failed, or it is installed."""
        with self._guard:
            if self.running() or self.failure:
                return
            try:
                out = _lock()
            except OSError:
                log.exception("retrieval install: cannot write %s", home())
                self.failure = "stopped"
                return
            if out is None:
                return
            if installed_python() is not None:
                out.close()
                return
            self._cancel = threading.Event()
            self._step = "environment"
            self._thread = threading.Thread(target=self._run, args=(out, self._cancel), name="retrieval-install", daemon=True)
            self._thread.start()

    def cancel(self) -> None:
        """End the running install, as at a shutdown or when the consent is withdrawn. It is not a failure."""
        with self._guard:
            self._cancel.set()
            child, thread = self._child, self._thread
            if child is not None and child.poll() is None:
                child.terminate()
        if thread is not None:
            thread.join(timeout=10)

    def _run(self, out: IO[bytes], cancel: threading.Event) -> None:
        with out:
            try:
                failure = self._install(out, cancel)
            except OSError as exc:
                log.exception("retrieval install stopped")
                failure = reason_in(str(exc))
        if not cancel.is_set():
            self.failure = failure
            log.info("retrieval install: %s (log %s)", failure or "done", home() / "install.log")

    def _install(self, out: IO[bytes], cancel: threading.Event) -> Optional[str]:
        base = home()
        out.truncate(0)
        (base / "installed.json").unlink(missing_ok=True)
        if not PYTHONS[0] <= sys.version_info[:2] <= PYTHONS[1]:
            out.write(f"Python {sys.version} has no build of {_pins()[0]}\n".encode())
            return "python"
        shutil.rmtree(base / "tmp", ignore_errors=True)
        (base / "tmp").mkdir(exist_ok=True)
        wheels = accelerator()
        free = shutil.disk_usage(base).free / 1e9
        out.write(f"installing for {wheels}; {free:.1f} GB free\n".encode())
        if free < FREE_GB[wheels]:
            return "disk_full"
        tmp = str(base / "tmp")
        env = {**os.environ, "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp, "PIP_CONFIG_FILE": os.devnull}
        for step, command in commands(wheels):
            self._step = step
            (base / "step").write_text(step, encoding="utf-8")
            began = out.seek(0, os.SEEK_END)
            with self._guard:
                if cancel.is_set():
                    return None
                self._child = subprocess.Popen(command, cwd=base, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                               stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            code = self._child.wait()
            if code or cancel.is_set():
                out.seek(began)
                said = out.read().decode("utf-8", "replace")
                out.write(f"\nstep {step} ended with exit code {code}\n".encode())
                return reason_in(said)
        mark = {"v": 1, "pins": _pins_digest(), "base": getattr(sys, "_base_executable", None) or sys.executable, "wheels": wheels}
        (base / "installed.json.new").write_text(json.dumps(mark), encoding="utf-8")
        os.replace(base / "installed.json.new", base / "installed.json")
        for leftover in ("pip-cache", "tmp"):
            shutil.rmtree(base / leftover, ignore_errors=True)
        return None
