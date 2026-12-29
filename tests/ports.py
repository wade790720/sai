"""A port for a server that a test starts itself, often in another process, some time after it chose the port."""

from __future__ import annotations

import random
import socket
import sys

#: Below the ports a system hands out for bind(0) and for outgoing calls (Linux from 32768, Windows from 49152).
PORTS = range(24000, 27000)
_held: list[socket.socket] = []


def _bound(port: int) -> socket.socket | None:
    sock = socket.socket()
    if sys.platform == "win32":  # else a port that another program holds on every address looks free
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        return None
    return sock


def free_port() -> int:
    """A port nothing listens on, and no other test gets while this process lives.

    bind(0) and close gives one that the next bind(0) of any process can get before the server starts. Here a socket
    on the port 3000 higher marks a port as taken, and the system frees it when the process ends."""
    for port in random.SystemRandom().sample(PORTS, len(PORTS)):
        if (mark := _bound(port + 3000)) is None:
            continue
        if (server := _bound(port)) is not None:
            server.close()
            _held.append(mark)
            return port
        mark.close()
    raise RuntimeError("no free port left")
