from __future__ import annotations

import io
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

DEFAULT_SAI_ROOT = Path(__file__).resolve().parent.parent
#: What load_yaml raises for a config file that exists but cannot be read or parsed.
CONFIG_READ_ERRORS = (OSError, ValueError, yaml.YAMLError)


def get_sai_root() -> Path:
    env = os.environ.get("SAI_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return DEFAULT_SAI_ROOT


def get_data_dir() -> Path:
    return get_sai_root() / "data"


def _canonical(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _inside(target: str, root: str) -> bool:
    try:
        return os.path.commonpath([target, root]) == root
    except ValueError:  # different drives
        return False


def real_data_dirs(*, include_vouched: bool = True) -> list[str]:
    """The person's real Sai data: this checkout, the default root, and a
    SAI_ROOT from .env files. When include_vouched is true, also a root the
    parent process names with SAI_REAL_ROOT (for start-up isolation). The write
    guard omits that: tests may set SAI_REAL_ROOT to a scratch tree to exercise
    cleanup refusals, and that tree must still accept writes under --allow-real-root.
    """
    package_root = DEFAULT_SAI_ROOT
    roots = {package_root, *_env_file_roots(package_root)}
    if include_vouched and os.environ.get("SAI_REAL_ROOT"):
        roots.add(Path(os.environ["SAI_REAL_ROOT"]))
    return sorted({_canonical(r / "data") for r in roots})


def _file_bytes(path: Path) -> bytes | None:
    # Only a missing file counts as absent: an unreadable one raises, so the guard fails closed.
    try:
        return path.read_bytes() if path.is_file() else None
    except FileNotFoundError:
        return None


_EnvKey = tuple[tuple[Path, bytes | None], ...]
_env_roots_cache: tuple[_EnvKey, tuple[Path, ...]] | None = None


def _env_file_roots(package_root: Path) -> tuple[Path, ...]:
    """SAI_ROOT values from the .env files, parsed again only when a file's
    bytes change, or it appears or disappears. The test write guard calls this
    on every write, and parsing .env.local each time was the largest cost of a
    local pytest run (SAI-650). The key is the bytes, not mtime and size: a
    same-size rewrite within one mtime tick must still be seen."""
    global _env_roots_cache
    files = [package_root / name for name in (".env", ".env.local")]
    key: _EnvKey = tuple((f, _file_bytes(f)) for f in files)
    if _env_roots_cache is None or _env_roots_cache[0] != key:
        roots: list[Path] = []
        try:
            from dotenv import dotenv_values

            for _, data in key:
                if data is None:
                    continue
                # Parse the bytes the key holds, so a write between read and parse cannot slip in.
                value = dotenv_values(stream=io.StringIO(data.decode("utf-8"), newline=None)).get("SAI_ROOT")
                if value:
                    roots.append(Path(value))
        except ImportError:
            pass
        _env_roots_cache = (key, tuple(roots))
    return _env_roots_cache[1]


def assert_isolated_root() -> None:
    """TEST-ISOLATION-002: a process started for an isolated smoke carries
    SAI_REQUIRE_ISOLATED_ROOT=1 and must exit before touching any file when its
    root is missing or resolves to the person's real data."""
    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") != "1":
        return
    raw = (os.environ.get("SAI_ROOT") or "").strip()
    if not raw:
        raise SystemExit("ISOLATION GUARD: SAI_REQUIRE_ISOLATED_ROOT=1 but SAI_ROOT is not set")
    data = _canonical(Path(raw).expanduser() / "data")
    for real in real_data_dirs():
        if _inside(data, real) or _inside(real, data):
            raise SystemExit("ISOLATION GUARD: SAI_ROOT resolves to the person's real Sai data; refusing to start")


def load_yaml(relative_path: str) -> dict[str, Any]:
    path = get_sai_root() / relative_path
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


def load_sai_config() -> dict[str, Any]:
    return load_yaml("config/sai.yaml")


def load_models_config() -> dict[str, Any]:
    return load_yaml("config/models.yaml")


def ensure_data_dirs() -> None:
    root = get_sai_root()
    for sub in ("memory", "logs", "events", "outcomes", "reviews", "proposals", "conversations", "cache"):
        (root / "data" / sub).mkdir(parents=True, exist_ok=True)
    (root / "data" / "events" / "runtime").mkdir(parents=True, exist_ok=True)
    (root / "data" / "knowledge" / "staging").mkdir(parents=True, exist_ok=True)


class RealDataWriteBlocked(BaseException):
    """A test or sandbox process tried to write the person's real Sai data.

    BaseException so a store's `except Exception` cannot hide the refusal.
    """


def _test_or_sandbox() -> bool:
    if os.environ.get("SAI_TEST_SANDBOX") == "1":
        return True
    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") == "1":
        return True
    return bool((os.environ.get("PYTEST_CURRENT_TEST") or "").strip())


def refuse_real_data_write(path: object) -> None:
    """Fail before a write whose resolved path sits inside real Sai data.

    Quiet when this process is an ordinary Sai run. The suite monkeypatch does
    not cover a pytest file outside tests/, and that file's change log follows
    get_data_dir() into the checkout data/.
    """
    if isinstance(path, int) or not _test_or_sandbox():
        return
    try:
        if isinstance(path, bytearray):
            raw = os.fsdecode(bytes(path))
        elif isinstance(path, bytes):
            raw = os.fsdecode(path)
        elif isinstance(path, str):
            raw = path
        elif isinstance(path, os.PathLike):
            fspath = os.fspath(path)
            raw = os.fsdecode(fspath) if isinstance(fspath, bytes) else fspath
        else:
            return
        target = _canonical(Path(raw))
    except (TypeError, ValueError, OSError):
        return
    for real in real_data_dirs(include_vouched=False):
        if _inside(target, real) or _inside(real, target):
            raise RealDataWriteBlocked(f"refusing a write inside real Sai data: {target}")


def _install_real_data_write_guard() -> None:
    import builtins
    import io
    import pathlib

    global _REAL_DATA_GUARD_INSTALLED
    if _REAL_DATA_GUARD_INSTALLED:
        return
    _REAL_DATA_GUARD_INSTALLED = True
    orig_open: Callable[..., Any] = builtins.open

    def guarded_open(file: object, mode: str = "r", *args: object, **kwargs: object) -> Any:
        if any(ch in mode for ch in "wax+"):
            refuse_real_data_write(file)
        return orig_open(file, mode, *args, **kwargs)

    builtins.open = guarded_open
    io.open = guarded_open
    # Python 3.10 binds io.open and os.mkdir onto pathlib's accessor at import,
    # which is before this hook, so Path.write_text would skip both wrappers.
    accessor = getattr(pathlib, "_NormalAccessor", None)
    if accessor is not None:
        accessor.open = staticmethod(guarded_open)
    orig_os_open: Callable[..., int] = os.open
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def guarded_os_open(
        path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        if flags & write_flags:
            refuse_real_data_write(path)
        if dir_fd is None:
            return orig_os_open(path, flags, mode)
        return orig_os_open(path, flags, mode, dir_fd=dir_fd)

    os.open = guarded_os_open

    def wrap(name: str, index: int, key: str) -> None:
        orig: Callable[..., Any] = getattr(os, name)

        def guarded(*args: object, **kwargs: object) -> Any:
            target = args[index] if len(args) > index else kwargs.get(key)
            if target is not None:
                refuse_real_data_write(target)
            return orig(*args, **kwargs)

        setattr(os, name, guarded)

    for name, index, key in (
        ("mkdir", 0, "path"),
        ("makedirs", 0, "name"),
        ("replace", 1, "dst"),
        ("rename", 1, "dst"),
    ):
        wrap(name, index, key)
    if accessor is not None:
        # Point the accessor at the wrappers, not the originals it captured at
        # import. The suite sandbox wraps these same slots afterwards and stays
        # the outer refusal when it is installed.
        for name in ("mkdir", "replace", "rename"):
            setattr(accessor, name, staticmethod(getattr(os, name)))


_REAL_DATA_GUARD_INSTALLED = False
_install_real_data_write_guard()
