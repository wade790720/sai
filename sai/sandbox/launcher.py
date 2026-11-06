"""The person's runtime starts, resets and stops the sandbox process (SPEC `sandbox.launcher`).

The child seeds its own root before it listens, so the parent never opens a
sandbox store and never seeds against its own stores.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from sai.sandbox import (DEFAULT_PORT, WORKSPACE_ID, SandboxRootError, assert_sandbox_root, delete_sandbox_root,
                         identity_proof, instance_id, sandbox_root_for, scrub_env)
from sai.sandbox.seed import read_marker

REPO = Path(__file__).resolve().parents[2]
LOG_CAP_BYTES = 1024 * 1024


class SandboxError(Exception):
    def __init__(self, code: str, status: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None  # a 3xx becomes an HTTPError: the answer must come from this port itself


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def read_identity(port: int, challenge: str, timeout: float = 1.0) -> Optional[dict[str, Any]]:
    """What the listener on the port says it is, or None (not HTTP, no answer, not JSON).
    Direct to 127.0.0.1: no proxy, no redirect."""
    url = f"http://127.0.0.1:{port}/v1/sandbox/identity?challenge={challenge}"
    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            body = json.loads(resp.read())
        return body if isinstance(body, dict) else None
    except (OSError, ValueError):
        return None


class SandboxLauncher:
    """One sandbox process per machine, tracked by the runtime that started it."""

    def __init__(self, sai_root: Path, *, port: Optional[int] = None, spawn: Callable[..., Any] = subprocess.Popen,
                 ready_timeout_s: float = 120.0, parent_origins: frozenset[str] | set[str] = frozenset()) -> None:
        self.sai_root = Path(sai_root)
        self._parent_origins = frozenset(parent_origins)
        self.port = port or int(os.environ.get("SAI_SANDBOX_PORT") or DEFAULT_PORT)
        self.root = sandbox_root_for(self.sai_root)
        self._spawn = spawn
        self._ready_timeout_s = ready_timeout_s
        self._proc: Any = None
        self._nonce: Optional[str] = None  # this launcher's secret for the child; only HMAC proofs of it go out
        self._lock = threading.Lock()

    def command(self) -> list[str]:
        return [sys.executable, "-m", "sai.runtime.server", "--sandbox", "--port", str(self.port)]

    def env(self) -> dict[str, str]:
        env = scrub_env(os.environ)
        env["SAI_ALLOWED_ORIGINS"] = ",".join(sorted(
            self._parent_origins | {origin.strip() for origin in env.get("SAI_ALLOWED_ORIGINS", "").split(",") if origin.strip()}
        ))
        env.pop("SAI_REQUIRE_ISOLATED_ROOT", None)  # the sandbox guard replaces it in the child
        # SAI_SANDBOX_PARENT_PID: the child exits when this runtime goes away.
        env.update(SAI_ROOT=str(self.root), SAI_WORKSPACE_ID=WORKSPACE_ID, SAI_REAL_ROOT=str(self.sai_root),
                   SAI_SANDBOX_PARENT_PID=str(os.getpid()), SAI_SANDBOX_NONCE=self._nonce or "",
                   PYTHONUNBUFFERED="1",
                   PYTHONPATH=os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH")) if p))
        return env

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _identified(self) -> bool:
        """The listener on the port is the child this launcher started, not any program: same pid, and it
        answers a fresh challenge with HMAC(nonce, challenge), so a recorded answer cannot be replayed."""
        if not self._alive() or not self._nonce:
            return False
        challenge = secrets.token_hex(16)
        ident = read_identity(self.port, challenge) or {}
        proof = ident.get("proof")
        return (ident.get("sandbox") is True and ident.get("workspace_id") == WORKSPACE_ID
                and ident.get("pid") == self._proc.pid and isinstance(proof, str)
                and hmac.compare_digest(proof, identity_proof(self._nonce, challenge)))

    def status(self) -> dict[str, Any]:
        marker = read_marker(self.root) or {}
        running = self._identified()
        return {"running": running, "port": self.port, "seeded_at": marker.get("seeded_at"),
                "instance_id": instance_id(self._nonce) if running and self._nonce else None}

    def start(self) -> dict[str, Any]:
        with self._lock:
            if not self._identified():
                self._stop_locked()
                self._start_locked()
        return self.status()

    def _start_locked(self) -> None:
        try:
            assert_sandbox_root(self.root, extra_real=[self.sai_root / "data"])
        except SandboxRootError:
            raise SandboxError("sandbox_root_refused", 500) from None
        if _listening(self.port):
            raise SandboxError("port_in_use")
        self.root.mkdir(parents=True, exist_ok=True)
        self._nonce = secrets.token_hex(16)
        log_path = self.root.parent / "sandbox.log"
        try:
            if log_path.stat().st_size > LOG_CAP_BYTES:
                os.replace(log_path, log_path.with_name("sandbox.log.1"))  # keep one old log, drop older ones
        except OSError:
            pass  # no log yet
        log = open(log_path, "ab")  # noqa: SIM115 — the child owns it
        try:
            self._proc = self._spawn(self.command(), cwd=str(REPO), env=self.env(), stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT)
        finally:
            log.close()
        deadline = time.monotonic() + self._ready_timeout_s
        while not self._identified():
            if self._proc.poll() is not None:
                self._proc = None
                raise SandboxError("sandbox_failed_to_start", 500)
            if time.monotonic() > deadline:
                self._stop_locked()
                raise SandboxError("sandbox_start_timeout", 504)
            time.sleep(0.2)

    def _stop_locked(self) -> None:
        proc, self._proc, self._nonce = self._proc, None, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
        return self.status()

    def reset(self) -> dict[str, Any]:
        """Stop, delete only the sandbox root (re-checked), reseed on start.
        A failed delete starts nothing: the child would reseed over a half-deleted root."""
        with self._lock:
            self._stop_locked()
            try:
                delete_sandbox_root(self.sai_root)
            except SandboxRootError:
                raise SandboxError("sandbox_root_refused", 500) from None
            except OSError:
                raise SandboxError("sandbox_reset_failed", 500) from None
            self._start_locked()
        return self.status()
