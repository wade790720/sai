"""Raw HTTP/1.1 response reader for loopback tests (RUNTIME-NET-001).

Keep-alive responses are framed by Content-Length. Reading until EOF hangs
forever against Sai's supported HTTP/1.1 contract.
"""

from __future__ import annotations

import socket


def read_one_response(sock: socket.socket, *, timeout: float = 8.0) -> bytes:
    """Return headers+body for a single response. Content-Length preferred."""
    sock.settimeout(timeout)
    data = b""
    try:
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(65536)
            if not chunk:
                return data
            data += chunk
    except (ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout):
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
    except (ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout):
        pass

    return header_blob + b"\r\n\r\n" + body
