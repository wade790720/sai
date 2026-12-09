"""Build the Python environment of Sai's own retrieval server, once a person has consented to retrieval.

It lives in ~/.sai/retrieval (SAI_RETRIEVAL_HOME moves it): outside the checkout, so an update keeps it, and
shared by every runtime of this user. An isolated runtime (SAI_REQUIRE_ISOLATED_ROOT=1) keeps its own under
SAI_ROOT. Sai's own interpreter builds it with venv and pip.

  env-<pins>/    one virtualenv for each set of pins, so a checkout with other pins replaces nothing
    installed.json  written last; without it the virtualenv does not count
    doubted.json    installed.json, renamed by a retry after a crash: the next install checks before it builds
  wheels.json    the wheels the last build started with, and its env-<pins>. venv --clear empties env-<pins>/, so
                 after a stopped build only this file keeps the GPU packages when a retry cannot read the card
  install.log    pip's output, and the lock: one process tree at a time holds it open
  step           the step of the running install, for another runtime to show
  pip-cache/     kept after a failure so a retry downloads less, deleted after a successful build
  tmp/           emptied when an install starts, deleted after a successful build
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

from sai.paths import get_sai_root

REQUIREMENTS = Path(__file__).resolve().parents[1] / "retrieval_server_requirements.txt"
#: The pinned transformers needs 3.10; the pinned torch has no wheels after 3.13.
PYTHONS = ((3, 10), (3, 13))
#: pip before 25.2 does not resume a broken download by default.
PIP = "pip==26.3"
PYPI = "https://pypi.org/simple"
TORCH_INDEX = "https://download.pytorch.org/whl/"
#: Free space to start an install. Measured for cu124: 7.5 GB at the peak; 7 GB stay, the 2.4 GB of models included.
FREE_GB = {"cu124": 10, "cpu": 5}
#: The server peaks at 3.2 GB of graphics memory. With a smaller card it runs on the CPU.
GPU_MIN_MB = 3900
#: The compute capabilities that the cu124 build of torch 2.6.0 has kernels for. RTX 50 cards are 12.0.
GPU_COMPUTE = (5.0, 9.0)
#: CUDA 12 programs need at least this driver.
GPU_DRIVER = 527 if sys.platform == "win32" else 525
IMPORTS = "import torch, sentence_transformers, fastapi, uvicorn"
#: The imports alone miss a damaged file that only a later call loads. It reads RECORD itself, because
#: Distribution.files leaves out missing files since Python 3.12. Python rewrites the .pyc files.
CHECK = """
import base64, csv, hashlib
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata

def damaged(file):
    path, (kind, _, wanted) = file
    found = hashlib.new(kind)
    try:
        with open(path, "rb") as raw:
            while part := raw.read(1 << 20):
                found.update(part)
    except OSError:
        return True
    return base64.urlsafe_b64encode(found.digest()).rstrip(b"=").decode() != wanted

files = [(str(d.locate_file(row[0])), row[1].partition("=")) for d in metadata.distributions()
         for row in csv.reader((d.read_text("RECORD") or "").splitlines()) if row[1] and not row[0].endswith(".pyc")]
with ThreadPoolExecutor(4) as pool:
    bad = [path for (path, _), is_bad in zip(files, pool.map(damaged, files)) if is_bad]
if bad:
    raise SystemExit(f"{len(bad)} damaged files: {bad[:5]}")
""" + IMPORTS
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

#: What a failed step printed, and the reason the person sees. The first match wins.
REASONS = (
    ("disk_full", ("no space left on device", "errno 28", "winerror 112", "not enough space", "os error 112")),
    ("vc_redist", ("visual c++ redistributable",)),
    ("gpu", ("cuda out of memory", "cuda error", "no kernel image")),
    ("no_network", ("connection broken", "newconnectionerror", "max retries exceeded", "getaddrinfo failed",
                    "name resolution", "couldn't connect", "connecterror", "connecttimeout", "readtimeout",
                    "read timed out", "failed to establish a new connection", "cannot send a request")),
    ("python", ("no matching distribution found", "no module named ensurepip", "ensurepip is disabled", "no module named venv")),
)

log = logging.getLogger(__name__)


def reason_in(output: str) -> str:
    low = output.lower()
    return next((reason for reason, signs in REASONS if any(s in low for s in signs)), "stopped")


def home() -> Path:
    named = (os.environ.get("SAI_RETRIEVAL_HOME") or "").strip()
    if named:
        return Path(named).expanduser().resolve()
    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") == "1":
        return get_sai_root() / "retrieval"
    return Path.home() / ".sai" / "retrieval"


def _pins() -> list[str]:
    lines = (line.strip() for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def pins_digest() -> str:
    return hashlib.sha256("\n".join(_pins()).encode()).hexdigest()[:8]


def env_dir() -> Path:
    return home() / f"env-{pins_digest()}"


def _env_python() -> Path:
    return env_dir() / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def installed_python() -> Optional[Path]:
    """The environment's Python, or None when it is absent, half built or in doubt, or its base Python is gone."""
    try:
        mark = json.loads((env_dir() / "installed.json").read_text(encoding="utf-8"))
        ok = mark["v"] == 1 and Path(mark["base"]).is_file()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return _env_python() if ok and _env_python().is_file() else None


def doubt() -> None:
    """A retry after a crash: the environment counts again only after the next install has checked or rebuilt it."""
    try:
        os.replace(env_dir() / "installed.json", env_dir() / "doubted.json")
    except OSError as exc:
        log.warning("retrieval install: cannot set %s in doubt: %s", env_dir(), exc)


def accelerator() -> Optional[str]:
    """cu124 with an NVIDIA card that holds both models and that the pinned torch supports, cpu with another card.
    None when nvidia-smi cannot say: there is no card, or its driver is being updated."""
    smi = shutil.which("nvidia-smi")
    if smi is None:
        return None
    try:
        out = subprocess.run([smi, "--query-gpu=memory.total,compute_cap,driver_version", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=20, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if out.returncode:
            return None
        memory, compute, driver = out.stdout.splitlines()[0].split(",")
        fits = (int(memory) >= GPU_MIN_MB and GPU_COMPUTE[0] <= float(compute) <= GPU_COMPUTE[1]
                and int(driver.split(".")[0]) >= GPU_DRIVER)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
    return "cu124" if fits else "cpu"


def check_command() -> list[str]:
    return [str(_env_python()), "-I", "-c", CHECK]


def commands(wheels: str) -> list[tuple[str, list[str]]]:
    """(step, command) in order. --isolated and PIP_CONFIG_FILE keep another index in a pip.ini out of it;
    only torch comes from PyTorch's index, and nothing is built from source. ensurepip is its own step because
    venv runs it on a pipe: it would not hold install.log, the lock, after a cancel."""
    python = str(_env_python())
    pip = [python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input",
           "--cache-dir", str(home() / "pip-cache"), "install", "--progress-bar", "off", "--only-binary", ":all:"]
    torch = next(pin for pin in _pins() if pin.startswith("torch=="))
    return [
        ("environment", [sys.executable, "-I", "-m", "venv", "--clear", "--without-pip", str(env_dir())]),
        ("environment", [python, "-I", "-m", "ensurepip"]),
        ("environment", [*pip, "--index-url", PYPI, PIP]),
        ("torch", [*pip, "--index-url", TORCH_INDEX + wheels, "--no-deps", torch]),
        ("packages", [*pip, "--index-url", PYPI, "-r", str(REQUIREMENTS)]),
        ("packages", [python, "-I", "-c", IMPORTS]),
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
    """The install as one runtime sees it. A failure stays until a person retries, so no chat turn starts an install again."""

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
        shutil.rmtree(base / "tmp", ignore_errors=True)
        (base / "tmp").mkdir(exist_ok=True)
        tmp = str(base / "tmp")
        env = {**os.environ, "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp, "PIP_CONFIG_FILE": os.devnull}
        installed, doubted = env_dir() / "installed.json", env_dir() / "doubted.json"
        can_build = PYTHONS[0] <= sys.version_info[:2] <= PYTHONS[1]
        built = self._built_for(doubted)
        wheels = (
            (accelerator() if can_build else None)
            or built
            or self._built_for(installed)
            or self._built_for(base / "wheels.json", env_dir().name)
            or "cpu"
        )
        if built == wheels:
            failure = self._command("check", check_command(), out, env, cancel)
            if cancel.is_set():
                return None
            if failure is None:
                os.replace(doubted, installed)
            if failure != "stopped":
                return failure
        if not can_build:
            out.write(f"Python {sys.version} has no build of {_pins()[0]}\n".encode())
            return "python"
        free = shutil.disk_usage(base).free / 1e9
        out.write(f"installing for {wheels}; {free:.1f} GB free\n".encode())
        if free < FREE_GB[wheels]:
            return "disk_full"
        started = base / "wheels.json.new"
        started.write_text(json.dumps({"wheels": wheels, "env": env_dir().name}), encoding="utf-8")
        os.replace(started, base / "wheels.json")
        env_dir().mkdir(exist_ok=True)
        for stale in (installed, doubted):
            stale.unlink(missing_ok=True)
        for step, command in commands(wheels):
            failure = self._command(step, command, out, env, cancel)
            if failure or cancel.is_set():
                return failure
        mark = {"v": 1, "base": getattr(sys, "_base_executable", None) or sys.executable, "wheels": wheels}
        fresh = env_dir() / "installed.json.new"
        fresh.write_text(json.dumps(mark), encoding="utf-8")
        os.replace(fresh, installed)
        for leftover in ("pip-cache", "tmp"):
            shutil.rmtree(base / leftover, ignore_errors=True)
        return None

    @staticmethod
    def _built_for(mark: Path, env: str | None = None) -> Optional[str]:
        """The wheels `mark` names, when they are a build this version knows and, with `env`, were for that environment."""
        try:
            data = json.loads(mark.read_text(encoding="utf-8"))
            wheels = data["wheels"]
            return wheels if wheels in FREE_GB and (env is None or data.get("env") == env) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _command(self, step: str, command: list[str], out: IO[bytes], env: dict[str, str], cancel: threading.Event) -> Optional[str]:
        """Run one step. None when it worked or was cancelled, else the reason it failed."""
        self._step = step
        (home() / "step").write_text(step, encoding="utf-8")
        began = out.seek(0, os.SEEK_END)
        try:
            with self._guard:
                if cancel.is_set():
                    return None
                self._child = subprocess.Popen(command, cwd=home(), env=env, stdin=subprocess.DEVNULL, stdout=out,
                                               stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            code = self._child.wait()
        except OSError as exc:
            out.write(f"{exc}\n".encode())
            code = -1
        if not code or cancel.is_set():
            return None
        out.seek(began)
        said = out.read().decode("utf-8", "replace")
        out.write(f"\nstep {step} ended with exit code {code}\n".encode())
        return reason_in(said)
