"""A MOCK of sai/retrieval_server.py: its command line and its /health answer, no model."""

from __future__ import annotations

import argparse
from unittest.mock import patch

from sai import retrieval_server

# Few imports: under load, starting Python is most of what the tests wait for.
_SERVER = """
import json, sys
from socketserver import StreamRequestHandler, ThreadingTCPServer
a = dict(zip(sys.argv[1::2], sys.argv[2::2], strict=True))
if a.keys() - KNOWN: sys.exit(f"unrecognized arguments: {a.keys() - KNOWN}")
body = json.dumps({"models": {"embed": a["--embed-model"], "rerank": a["--rerank-model"]}, "state": "ready"}).encode()
class H(StreamRequestHandler):
    def handle(self):
        for line in self.rfile:  # keeps the connection: close-per-request resets loopback connections on Windows (ADR-052)
            if line == b"\\r\\n": self.wfile.write(b"HTTP/1.1 200 OK\\r\\nContent-Length: %d\\r\\n\\r\\n" % len(body) + body)
ThreadingTCPServer.allow_reuse_address = ThreadingTCPServer.daemon_threads = True
ThreadingTCPServer((a["--host"], int(a["--port"])), H).serve_forever()
"""


def _flags_of_the_server() -> set[str]:
    """Read from the parser that main() builds, so the stub refuses what the real server refuses."""
    parsers: list[argparse.ArgumentParser] = []

    def stop(parser: argparse.ArgumentParser) -> None:
        parsers.append(parser)
        raise SystemExit

    with patch.object(argparse.ArgumentParser, "parse_args", stop):
        try:
            retrieval_server.main()
        except SystemExit:
            pass
    return {flag for action in parsers[0]._actions if action.nargs != 0 for flag in action.option_strings}


STUB = f"KNOWN = {_flags_of_the_server()!r}\n{_SERVER}"
