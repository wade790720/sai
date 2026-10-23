"""SAI-V4-PRODUCTION-M7 (ADR-069, SPEC `sandbox`): a separate demo runtime.

Shared pieces: the isolated-root guard, the child environment scrub, the
process egress guard and a delete that never leaves the sandbox root.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import socket
import stat
import sys
import time
from pathlib import Path
from typing import Iterable, Mapping, Optional

from sai.paths import _canonical, _inside, real_data_dirs

WORKSPACE_ID = "workspace.sandbox"
DEFAULT_PORT = 8788
SEED_MARKER = "sandbox_seed.json"
_SECRET_NAME = re.compile(r"(API_KEY|_TOKEN|_SECRET|SECRET_KEY|_PASSWORD)$")
#: What the child needs from the OS; everything else (keys, tokens, other tools' settings) stays out.
_ENV_ALLOW = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
              "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "LANG", "LC_ALL",
              "LC_CTYPE", "TZ", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS"}


class SandboxRootError(SystemExit):
    """Refuses before any store is opened (a SystemExit, like assert_isolated_root)."""


def sandbox_root_for(sai_root: Path) -> Path:
    return Path(sai_root) / "data" / "sandbox" / "root"


def assert_sandbox_root(root: Optional[str | Path], extra_real: Iterable[str | Path] = ()) -> str:
    """The guard rule. After realpath (follows "..", symlinks, junctions):
    1. the root is a direct child of a folder `data/sandbox/`;
    2. it does not equal or contain any of the person's data dirs;
    3. when it lies inside one of them (D), its parent is exactly D/sandbox.
    Returns the canonical root."""
    if not root or not str(root).strip():
        raise SandboxRootError("SANDBOX GUARD: SAI_ROOT is not set")
    c = _canonical(Path(root).expanduser())
    parent = os.path.dirname(c)
    if os.path.basename(parent) != "sandbox" or os.path.basename(os.path.dirname(parent)) != "data":
        raise SandboxRootError("SANDBOX GUARD: the sandbox root must be directly under data/sandbox/")
    reals = set(real_data_dirs()) | {_canonical(Path(p)) for p in extra_real}
    for real in reals:
        if _inside(real, c):
            raise SandboxRootError("SANDBOX GUARD: the sandbox root contains the person's data; refusing")
        if _inside(c, real) and parent != os.path.join(real, "sandbox"):
            raise SandboxRootError("SANDBOX GUARD: the sandbox root is inside the person's data; refusing")
    return c


def instance_id(nonce: str) -> str:
    """A non-secret id of one sandbox process: the UI compares it on both runtimes."""
    return hashlib.sha256(nonce.encode()).hexdigest()[:16]


CHALLENGE = re.compile(r"[0-9a-f]{32,128}")


def identity_proof(nonce: str, challenge: str) -> str:
    """HMAC-SHA256(nonce, challenge): proves the listener knows the launcher's nonce without revealing it."""
    return hmac.new(nonce.encode(), challenge.encode(), hashlib.sha256).hexdigest()


def scrub_env(env: Mapping[str, str]) -> dict[str, str]:
    """An allowlisted copy: OS basics, SAI_* and PYTHON* settings, never a provider key or other secret."""
    from sai.models.provider_keys import PROVIDER_KEY_SLOTS
    from sai.models.secrets import _REDACT_ENV_NAMES

    known = {s.env for s in PROVIDER_KEY_SLOTS} | set(_REDACT_ENV_NAMES)
    return {k: v for k, v in env.items()
            if (k.upper() in _ENV_ALLOW or k.upper().startswith(("SAI_", "PYTHON")))
            and k not in known and not _SECRET_NAME.search(k.upper())}


def install_egress_guard() -> None:
    """The sandbox process never reaches a non-loopback host."""
    import ipaddress

    def local(host: object) -> bool:
        h = (host.decode() if isinstance(host, bytes) else str(host or "")).strip("[]").lower()
        if h in ("", "localhost"):
            return True
        try:
            return ipaddress.ip_address(h.split("%")[0]).is_loopback
        except ValueError:
            return False

    connect, connect_ex, getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def check(sock: socket.socket, address: object) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not local(address[0]):  # type: ignore[index]
            raise ConnectionRefusedError("sandbox: network egress is off")

    socket.socket.connect = lambda s, a, *x, **k: (check(s, a), connect(s, a, *x, **k))[1]  # type: ignore[method-assign]
    socket.socket.connect_ex = lambda s, a, *x, **k: (check(s, a), connect_ex(s, a, *x, **k))[1]  # type: ignore[method-assign]

    def guarded_getaddrinfo(host, *a, **k):  # type: ignore[no-untyped-def]
        if host not in (None, "") and not local(host):
            raise socket.gaierror("sandbox: network egress is off")
        return getaddrinfo(host, *a, **k)

    socket.getaddrinfo = guarded_getaddrinfo


def _is_link(entry: os.DirEntry) -> bool:
    if entry.is_symlink():
        return True
    attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _remove_tree(path: str) -> None:
    """rmtree that removes a link or junction itself and never walks into it
    (Python 3.10's rmtree follows Windows junctions)."""
    for entry in os.scandir(path):
        if _is_link(entry):
            try:
                os.unlink(entry.path)
            except OSError:
                os.rmdir(entry.path)  # a directory junction
        elif entry.is_dir(follow_symlinks=False):
            _remove_tree(entry.path)
        else:
            os.chmod(entry.path, stat.S_IWRITE)
            os.unlink(entry.path)
    os.rmdir(path)


def delete_sandbox_root(sai_root: Path) -> bool:
    """Deletes ONLY <sai_root>/data/sandbox/root, re-checked after realpath."""
    root = sandbox_root_for(sai_root)
    if not os.path.lexists(root):
        return False
    box = _canonical(Path(sai_root) / "data" / "sandbox")
    c = assert_sandbox_root(root, extra_real=[Path(sai_root) / "data"])
    if os.path.dirname(c) != box or c == box:
        raise SandboxRootError("SANDBOX GUARD: reset target is not inside data/sandbox/")
    _remove_tree(c)
    return True


__all__ = ["CHALLENGE", "WORKSPACE_ID", "DEFAULT_PORT", "SEED_MARKER", "SandboxRootError", "assert_sandbox_root",
           "delete_sandbox_root", "identity_proof", "install_egress_guard", "instance_id", "sandbox_root_for",
           "scrub_env"]


def wait_for_process_exit(pid: int, poll_s: float = 2.0) -> None:
    """Returns when process `pid` has exited (the launcher's runtime)."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return  # already gone
        kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)  # INFINITE
        kernel32.CloseHandle(handle)
        return
    while os.getppid() == pid:
        time.sleep(poll_s)
