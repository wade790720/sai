"""The bytes that an export writes for one source: its stored original, or a stand-in when it never had one."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DamagedOriginal(OSError):
    """The stored bytes are not the ones their name says, so they replace no copy."""


class Original:
    """`version` changes when the bytes do. The bytes are read once, when they are first asked for."""

    def __init__(self, version: str, load: Callable[[], bytes]) -> None:
        self.version = version
        self._load = load
        self._data: bytes | None = None

    @classmethod
    def of(cls, content: bytes | Path) -> Original:
        """Bytes, or the path of a stored file whose name is the SHA-256 of its bytes."""
        if isinstance(content, (bytes, bytearray)):
            data = bytes(content)
            return cls(sha(data), lambda: data)
        path = Path(content)

        def whole() -> bytes:
            data = path.read_bytes()
            if sha(data) != path.name:
                raise DamagedOriginal(f"damaged: {path.name}")
            return data

        return cls(f"file:{path}", whole)

    @property
    def data(self) -> bytes:
        if self._data is None:
            self._data = self._load()
        return self._data

    @property
    def damaged(self) -> bool:
        """Reads the bytes. A file that cannot be read now is not damaged: the read that needs it says so."""
        try:
            _ = self.data
        except OSError as exc:
            return isinstance(exc, DamagedOriginal)
        return False


def stand_in(url: str, imported_at: str) -> bytes:
    return f"來源：{url}\n匯入時間：{imported_at}\n".encode()


def http_url(uri: str) -> str:
    text = uri.strip()
    return text if text.lower().startswith(("http://", "https://")) else ""
