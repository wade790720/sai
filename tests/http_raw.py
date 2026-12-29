"""Raw HTTP/1.1 response reader for loopback tests (RUNTIME-NET-001).

Keep-alive responses are framed by Content-Length. Reading until EOF hangs
forever against Sai's supported HTTP/1.1 contract.
"""

from __future__ import annotations

import socket
import threading
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from _typeshed import ReadableBuffer, WriteableBuffer


@dataclass
class Flow:
    """One accepted connection: where it came from, and the bytes the server's own socket gave and took."""

    peer: Any
    received: bytearray = field(default_factory=bytearray)
    sent: bytearray = field(default_factory=bytearray)
    closed: threading.Event = field(default_factory=threading.Event)


class _RecordedSocket(socket.socket):
    def __init__(self, accepted: socket.socket, flow: Flow) -> None:
        timeout = accepted.gettimeout()
        super().__init__(accepted.family, accepted.type, accepted.proto, fileno=accepted.detach())
        self.settimeout(timeout)
        self.flow = flow

    def recv(self, bufsize: int, flags: int = 0, /) -> bytes:
        data = super().recv(bufsize, flags)
        self.flow.received += data
        return data

    def recv_into(self, buffer: WriteableBuffer, nbytes: int = 0, flags: int = 0) -> int:
        n = super().recv_into(buffer, nbytes, flags)
        self.flow.received += memoryview(buffer)[:n]
        return n

    def sendall(self, data: ReadableBuffer, flags: int = 0, /) -> None:
        super().sendall(data, flags)
        self.flow.sent += data


class RecordingServer(ThreadingHTTPServer):
    """A filter program on the machine can answer a loopback request itself or change it on the way, so what the
    client sent does not say what the server got. `flows` does."""

    flows: list[Flow]

    def server_activate(self) -> None:
        self.flows = []
        super().server_activate()

    def get_request(self) -> tuple[socket.socket, Any]:
        accepted, peer = super().get_request()
        self.flows.append(Flow(peer))
        return _RecordedSocket(accepted, self.flows[-1]), peer

    def shutdown_request(self, request: Any) -> None:
        super().shutdown_request(request)
        request.flow.closed.set()


def changed_on_the_way(sent: bytes, flows: list[Flow]) -> list[bytes]:
    """What the server got that is not the start of what the client sent; empty when nothing came between them."""
    return [bytes(f.received) for f in flows if not sent.startswith(bytes(f.received))]


def read_one_response(sock: socket.socket, *, timeout: float = 8.0) -> bytes:
    sock.settimeout(timeout)
    data = b""
    try:
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                return data
            data += chunk
    except (ConnectionResetError, ConnectionAbortedError, TimeoutError):
        return data

    header_blob, body = data.split(b"\r\n\r\n", 1)
    length: int | None = None
    for line in header_blob.split(b"\r\n")[1:]:
        if line.lower().startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError:
                length = None
            break

    try:
        if length is None:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                body += chunk
        else:
            while len(body) < length:
                chunk = sock.recv(min(65536, length - len(body)))
                if not chunk:
                    break
                body += chunk
            body = body[:length]
    except (ConnectionResetError, ConnectionAbortedError, TimeoutError):
        pass

    return header_blob + b"\r\n\r\n" + body
