"""Test sandbox (TEST-ISOLATION-001): automated tests are isolated by default.

Three layers, installed for the whole pytest session by tests/conftest.py:

1. Per-test data root. Every test runs with SAI_ROOT = a fresh temp root
   (config/ copied in, read-only fixtures copied in, empty data/). Every
   store that derives its path from get_sai_root()/get_data_dir() therefore
   lands in the test's own tmp dir, no fixture has to override each store.

2. Write boundary. The low-level file operations (open for writing, os.open
   with write flags, replace/rename/remove/mkdir/rmdir, pathlib's accessor,
   sqlite3.connect) refuse any target that canonically resolves inside a
   PROTECTED root: the real data/ directory, .env, .env.local and config/.
   Canonical = realpath (symlinks, junctions, "..", relative paths resolved)
   + normcase, then os.path.commonpath, never a string prefix. The error is
   a BaseException, so a store's `except Exception` cannot swallow it, and
   every violation is also recorded and fails the test at teardown.

3. Egress boundary. Socket connects and DNS lookups to anything that is not
   loopback are refused, API keys in the environment notwithstanding. A test
   that must reach a real provider marks itself `@pytest.mark.real_provider`
   AND the run sets SAI_TEST_REAL_PROVIDERS=1; it still runs inside layers 1-2.

Production code is untouched: nothing here is imported outside tests.
"""

from __future__ import annotations

import builtins
import contextlib
import io
import ipaddress
import os
import pathlib
import shutil
import socket
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
_REMOVALS = frozenset({"remove", "unlink", "rmdir", "Path.unlink", "Path.rmdir"})
_SRC_DST_FD = frozenset({"replace", "rename", "link"})


class SandboxViolation(BaseException):
    """Not an Exception: `except Exception` in a store must not hide it."""


def canonical_link(path: Any) -> str:
    """For removals: resolve the parent, keep the last component. Deleting a
    link removes the link, not what it points to."""
    p = os.path.abspath(os.fspath(path))
    return os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)))


def canonical(path: Any) -> str:
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def inside(target: str, root: str) -> bool:
    try:
        return os.path.commonpath([target, root]) == root
    except ValueError:  # different drives
        return False


def real_roots() -> list[str]:
    from sai import paths

    roots = {REPO, paths.DEFAULT_SAI_ROOT}
    env_root = os.environ.get("SAI_ROOT")
    if env_root:
        roots.add(Path(env_root))
    out: set[str] = set()
    for r in roots:
        for rel in ("data", ".env", ".env.local", "config"):
            out.add(canonical(Path(r) / rel))
    # TEST-ISOLATION-003: generated UI bundles are working files; tests export to tmp.
    out.add(canonical(REPO / "ui" / "src" / "generated"))
    return sorted(out)


def credential_env_names() -> list[str]:
    """Every variable the real .env / .env.local sets (names only, values are
    never read into the report) plus the provider key names Sai knows. Normal
    tests run without any of them, so a configured key cannot cause egress."""
    names = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "SAI_LOCAL_API_KEY", "SAI_RETRIEVAL_API_KEY", "MOONSHOT_API_KEY", "KIMI_API_KEY",
             "GROQ_API_KEY", "OPENROUTER_API_KEY", "DASHSCOPE_API_KEY", "QWEN_API_KEY", "GEMINI_API_KEY",
             "GOOGLE_API_KEY", "NOTION_TOKEN", "YOUTUBE_API_KEY", "BRAVE_SEARCH_API_KEY", "TAVILY_API_KEY"}
    try:
        from dotenv import dotenv_values

        for name in (".env", ".env.local"):
            if (REPO / name).is_file():
                names |= set(dotenv_values(REPO / name))
    except ImportError:
        pass
    names.discard("SAI_ROOT")
    return sorted(names)


class Sandbox:
    def __init__(self) -> None:
        self.protected = real_roots()
        self.credential_env = credential_env_names()
        self.violations: list[str] = []
        self.enforce = os.environ.get("SAI_TEST_GUARD", "enforce") != "detect"
        self.allow_egress = False
        self._orig: dict[str, Any] = {}

    def check_write(self, target: Any, op: str) -> None:
        if isinstance(target, int):
            return
        try:
            c = canonical_link(target) if op in _REMOVALS else canonical(target)
        except (TypeError, ValueError):
            return
        for root in self.protected:
            if inside(c, root):
                self._violate(f"{op} into protected real data: {self._short(c)}")

    def check_connect(self, host: Any, op: str) -> None:
        if self.allow_egress:
            return
        if _is_local(host):
            return
        self._violate(f"{op} to non-loopback {host!r} (real network egress)")

    def _violate(self, msg: str) -> None:
        self.violations.append(msg)
        if self.enforce:
            raise SandboxViolation(msg)

    @staticmethod
    def _short(c: str) -> str:
        repo = canonical(REPO)
        return "<repo>" + c[len(repo):] if c.startswith(repo) else "<outside-repo>/" + os.path.basename(c)

    @contextlib.contextmanager
    def expect(self, fragment: str = ""):
        """Run a block that MUST be refused; the refusal is not held against the test."""
        mark = len(self.violations)
        try:
            yield
        except SandboxViolation:
            pass
        else:
            raise AssertionError("expected the sandbox to refuse this")
        new = self.violations[mark:]
        del self.violations[mark:]
        assert new and fragment in new[0], new

    def install(self) -> None:
        sb = self
        o = self._orig
        o["open"] = builtins.open

        def guarded_open(file, mode="r", *a, **kw):
            if any(ch in str(mode) for ch in "wax+"):
                sb.check_write(file, "open")
            return o["open"](file, mode, *a, **kw)

        builtins.open = guarded_open
        io.open = guarded_open

        o["os.open"] = os.open
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

        def guarded_os_open(path, flags, *a, **kw):
            if flags & write_flags:
                sb.check_write(_at(path, kw.get("dir_fd")), "os.open")
            return o["os.open"](path, flags, *a, **kw)

        os.open = guarded_os_open

        def wrap(module: Any, name: str, params: tuple[str | None, ...]) -> None:
            """params: the CPython name of each leading positional parameter, None for one the call does not write."""
            key = f"{getattr(module, '__name__', module)}.{name}"
            orig = getattr(module, name)
            o[key] = (module, name, orig)
            fd_kws = ("src_dir_fd", "dst_dir_fd") if name in _SRC_DST_FD else ("dir_fd", "dir_fd")

            def guarded(*a, **kw):
                for i, param in enumerate(params):
                    if param is None:
                        continue
                    if i < len(a):
                        target = a[i]
                    elif param in kw:
                        target = kw[param]
                    else:
                        continue
                    sb.check_write(_at(target, kw.get(fd_kws[i])), name)
                return orig(*a, **kw)

            setattr(module, name, guarded)

        # link writes only dst, but a hard link to a protected file is a second way to write into it
        for name, params in (
            ("replace", ("src", "dst")),
            ("rename", ("src", "dst")),
            ("remove", ("path",)),
            ("unlink", ("path",)),
            ("mkdir", ("path",)),
            ("makedirs", ("name",)),
            ("rmdir", ("path",)),
            ("symlink", (None, "dst")),
            ("link", ("src", "dst")),
            ("utime", ("path",)),
        ):
            wrap(os, name, params)
        for name, params in (
            ("rmtree", ("path",)),
            ("move", ("src", "dst")),
            ("copy", (None, "dst")),
            ("copy2", (None, "dst")),
            ("copyfile", (None, "dst")),
            ("copytree", (None, "dst")),
        ):
            wrap(shutil, name, params)
        acc = getattr(pathlib, "_NormalAccessor", None)  # Python <= 3.10 binds os.* at import
        if acc is not None:
            o["accessor.open"] = acc.open
            acc.open = staticmethod(guarded_open)
            for name, written in (("mkdir", (0,)), ("unlink", (0,)), ("rmdir", (0,)), ("rename", (0, 1)),
                                  ("replace", (0, 1)), ("symlink", (1,))):  # Path.touch calls os.open, which is guarded
                if hasattr(acc, name):
                    orig = getattr(acc, name)
                    o[f"accessor.{name}"] = orig

                    def make(orig=orig, name=name, written=written):
                        def guarded(*a, **kw):
                            for i in written:
                                if i < len(a):
                                    sb.check_write(a[i], f"Path.{name}")
                            return orig(*a, **kw)
                        return staticmethod(guarded)

                    setattr(acc, name, make())
        o["sqlite3.connect"] = sqlite3.connect

        def guarded_sqlite(database, *a, **kw):
            if str(database) != ":memory:":
                sb.check_write(database, "sqlite3.connect")
            return o["sqlite3.connect"](database, *a, **kw)

        sqlite3.connect = guarded_sqlite

        o["connect"] = socket.socket.connect
        o["connect_ex"] = socket.socket.connect_ex
        o["getaddrinfo"] = socket.getaddrinfo

        def guarded_connect(self_sock, address, *a, **kw):
            if self_sock.family in (socket.AF_INET, socket.AF_INET6):
                sb.check_connect(address[0], "connect")
            return o["connect"](self_sock, address, *a, **kw)

        def guarded_connect_ex(self_sock, address, *a, **kw):
            if self_sock.family in (socket.AF_INET, socket.AF_INET6):
                sb.check_connect(address[0], "connect")
            return o["connect_ex"](self_sock, address, *a, **kw)

        def guarded_getaddrinfo(host, *a, **kw):
            if host not in (None, "") and not _is_local(host):
                sb.check_connect(host, "DNS lookup")
            return o["getaddrinfo"](host, *a, **kw)

        for name, guarded in (("connect", guarded_connect), ("connect_ex", guarded_connect_ex)):
            setattr(socket.socket, name, guarded)
        socket.getaddrinfo = guarded_getaddrinfo


def _at(path: Any, dir_fd: int | None) -> Any:
    """A name given with dir_fd (shutil.rmtree's os.rmdir(name, dir_fd=fd)) is relative to that folder, not the cwd.
    Reads the folder from /proc: Windows has no dir_fd, and the tests do not run on macOS."""
    if dir_fd is None or isinstance(path, int) or os.path.isabs(path):
        return path
    return os.path.join(os.readlink(f"/proc/self/fd/{dir_fd}"), os.fsdecode(path))


def _is_local(host: Any) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    h = str(host or "").strip("[]").lower()
    if h in ("localhost", "localhost.localdomain", ""):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return h.endswith(".localhost")


SANDBOX = Sandbox()


def read_real(path: Path) -> bytes:
    """The only sanctioned way for a test to look at real data: read-only. Any
    write stays refused by the sandbox."""
    return Path(path).read_bytes()


READ_ONLY_COPIES = ("config", "data/knowledge/fixtures")


def make_test_root(tmp: Path, protected: Iterable[str]) -> Path:
    """A fresh SAI_ROOT for one test: copies of config/ and read-only fixtures,
    an empty data/. Refuses a root that is (or is inside) protected data."""
    root = (tmp / "sai-root").resolve()
    c = canonical(root)
    for p in protected:
        if inside(c, p) or inside(p, c):
            SANDBOX._violate("test root overlaps protected real data")
            raise SandboxViolation("test root overlaps protected real data")
    for rel in READ_ONLY_COPIES:
        src = REPO / rel
        if src.is_dir():
            shutil.copytree(src, root / rel)
    (root / "data").mkdir(parents=True, exist_ok=True)
    return root


__all__ = [
    "SANDBOX",
    "Sandbox",
    "SandboxViolation",
    "canonical",
    "credential_env_names",
    "inside",
    "make_test_root",
    "read_real",
    "real_roots",
]
