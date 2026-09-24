#!/usr/bin/env python3
"""RUNTIME-NET-001 — bounded loopback transport matrix.

Independent of feature tests. Measures ConnectionReset / timeout rates for:
  servers: py-http10-close, py-http11-close, py-http11-keepalive, node-close, node-keepalive
  clients: python-http.client, urllib
  addrs:   127.0.0.1, localhost, ::1
  modes:   new-connection (default), keep-alive (HTTP/1.1 only)

Does NOT modify AdGuard/firewall. Does NOT retry.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional


@dataclass
class Attempt:
    ok: bool
    kind: str  # success | reset | timeout | refused | incomplete | other
    ms: float
    detail: str = ""


@dataclass
class Cell:
    server: str
    client: str
    addr: str
    mode: str
    port: int
    attempts: int = 0
    success: int = 0
    reset: int = 0
    timeout: int = 0
    refused: int = 0
    incomplete: int = 0
    other: int = 0
    latencies_ms: list[float] = field(default_factory=list)

    def add(self, a: Attempt) -> None:
        self.attempts += 1
        if a.kind == "success":
            self.success += 1
            self.latencies_ms.append(a.ms)
        elif a.kind == "reset":
            self.reset += 1
        elif a.kind == "timeout":
            self.timeout += 1
        elif a.kind == "refused":
            self.refused += 1
        elif a.kind == "incomplete":
            self.incomplete += 1
        else:
            self.other += 1

    def summary(self) -> dict[str, Any]:
        lats = self.latencies_ms
        return {
            "server": self.server,
            "client": self.client,
            "addr": self.addr,
            "mode": self.mode,
            "port": self.port,
            "attempts": self.attempts,
            "success": self.success,
            "reset": self.reset,
            "timeout": self.timeout,
            "refused": self.refused,
            "incomplete": self.incomplete,
            "other": self.other,
            "reset_rate": (self.reset / self.attempts) if self.attempts else 0.0,
            "success_rate": (self.success / self.attempts) if self.attempts else 0.0,
            "latency_ms_median": statistics.median(lats) if lats else None,
            "latency_ms_p95": (
                statistics.quantiles(lats, n=20)[18] if len(lats) >= 20 else (max(lats) if lats else None)
            ),
        }


def _classify(exc: BaseException) -> str:
    if isinstance(exc, ConnectionResetError):
        return "reset"
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, socket.timeout):
        return "timeout"
    if isinstance(exc, BrokenPipeError):
        return "reset"
    win = getattr(exc, "winerror", None)
    if win in (10054, 10053):  # WSAECONNRESET, WSAECONNABORTED
        return "reset"
    if win == 10061:  # WSAECONNREFUSED
        return "refused"
    if isinstance(exc, urllib.error.URLError):
        return _classify(exc.reason) if isinstance(exc.reason, BaseException) else "other"
    msg = str(exc).lower()
    if "10054" in msg or "forcibly closed" in msg or "connection reset" in msg:
        return "reset"
    if "timed out" in msg:
        return "timeout"
    if "refused" in msg:
        return "refused"
    return "other"


# ---- minimal Python servers -------------------------------------------------

class _HandlerBase(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        body = b'{"ok":true,"diag":"runtime-net-001"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class HandlerHTTP10(_HandlerBase):
    protocol_version = "HTTP/1.0"


class HandlerHTTP11Close(_HandlerBase):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        body = b'{"ok":true,"diag":"runtime-net-001"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True


class HandlerHTTP11KeepAlive(_HandlerBase):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        body = b'{"ok":true,"diag":"runtime-net-001"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = False


def _start_py(handler_cls: type, host: str = "127.0.0.1") -> tuple[ThreadingHTTPServer, int, threading.Thread]:
    class QuietServer(ThreadingHTTPServer):
        def handle_error(self, request, client_address):  # noqa: ANN001
            # Client-side close after reading a keep-alive response is routine;
            # do not spam ConnectionResetError tracebacks into the matrix log.
            return

    httpd = QuietServer((host, 0), handler_cls)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port, t


# ---- Node servers -----------------------------------------------------------

_NODE_CLOSE = r"""
const http = require('http');
const server = http.createServer((req, res) => {
  const body = '{"ok":true,"diag":"runtime-net-001"}';
  res.writeHead(200, {
    'Content-Type': 'application/json',
    'Content-Length': Buffer.byteLength(body),
    'Connection': 'close',
  });
  res.end(body);
});
server.listen(0, '127.0.0.1', () => {
  process.stdout.write(String(server.address().port) + '\n');
});
"""

_NODE_KEEPALIVE = r"""
const http = require('http');
const server = http.createServer((req, res) => {
  const body = '{"ok":true,"diag":"runtime-net-001"}';
  res.writeHead(200, {
    'Content-Type': 'application/json',
    'Content-Length': Buffer.byteLength(body),
    'Connection': 'keep-alive',
  });
  res.end(body);
});
server.keepAliveTimeout = 5000;
server.listen(0, '127.0.0.1', () => {
  process.stdout.write(String(server.address().port) + '\n');
});
"""


def _start_node(script: str) -> tuple[subprocess.Popen, int]:
    proc = subprocess.Popen(
        ["node", "-e", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    if not line.isdigit():
        err = proc.stderr.read() if proc.stderr else ""
        proc.kill()
        raise RuntimeError(f"node server failed to start: stdout={line!r} stderr={err!r}")
    return proc, int(line)

# ---- clients ----------------------------------------------------------------

def _client_http_client(addr: str, port: int, *, keepalive: bool) -> Attempt:
    t0 = time.perf_counter()
    try:
        if addr == "::1":
            # http.client does not take IPv6 host with brackets cleanly for HTTPConnection
            conn = http.client.HTTPConnection("localhost", port, timeout=3, source_address=None)
            # Force AF_INET6 by connecting manually is hard; use 127.0.0.1 skip for ::1
            # Prefer raw socket to ::1 for this client path.
            sock = socket.create_connection(("::1", port), timeout=3)
            conn.sock = sock
        else:
            host = "127.0.0.1" if addr == "127.0.0.1" else addr
            conn = http.client.HTTPConnection(host, port, timeout=3)
        headers = {"Connection": "keep-alive"} if keepalive else {"Connection": "close"}
        conn.request("GET", "/diag", headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200 or b'"ok"' not in body:
            conn.close()
            return Attempt(False, "incomplete", (time.perf_counter() - t0) * 1000, f"status={resp.status}")
        if not keepalive:
            conn.close()
        else:
            conn.close()  # per-attempt metrics: still one request; reuse measured separately
        return Attempt(True, "success", (time.perf_counter() - t0) * 1000)
    except BaseException as exc:  # noqa: BLE001
        return Attempt(False, _classify(exc), (time.perf_counter() - t0) * 1000, f"{type(exc).__name__}:{exc}")


def _client_urllib(addr: str, port: int, *, keepalive: bool) -> Attempt:
    t0 = time.perf_counter()
    try:
        if addr == "::1":
            url = f"http://[::1]:{port}/diag"
        elif addr == "127.0.0.1":
            url = f"http://127.0.0.1:{port}/diag"
        else:
            url = f"http://localhost:{port}/diag"
        req = urllib.request.Request(url, headers={"Connection": "keep-alive" if keepalive else "close"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            body = resp.read()
            if resp.status != 200 or b'"ok"' not in body:
                return Attempt(False, "incomplete", (time.perf_counter() - t0) * 1000)
        return Attempt(True, "success", (time.perf_counter() - t0) * 1000)
    except BaseException as exc:  # noqa: BLE001
        return Attempt(False, _classify(exc), (time.perf_counter() - t0) * 1000, f"{type(exc).__name__}:{exc}")


def _client_keepalive_session(addr: str, port: int, n: int) -> list[Attempt]:
    """Many requests on one HTTP/1.1 connection."""
    out: list[Attempt] = []
    host = "127.0.0.1" if addr in ("127.0.0.1", "localhost") else addr
    if addr == "::1":
        # skip keepalive session on ::1 for simplicity in this harness
        return [Attempt(False, "other", 0, "skipped_ipv6_keepalive")]
    try:
        conn = http.client.HTTPConnection(host, port, timeout=3)
    except BaseException as exc:  # noqa: BLE001
        return [Attempt(False, _classify(exc), 0, str(exc))]
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            conn.request("GET", "/diag", headers={"Connection": "keep-alive"})
            resp = conn.getresponse()
            body = resp.read()
            if resp.status != 200 or b'"ok"' not in body:
                out.append(Attempt(False, "incomplete", (time.perf_counter() - t0) * 1000))
            else:
                out.append(Attempt(True, "success", (time.perf_counter() - t0) * 1000))
        except BaseException as exc:  # noqa: BLE001
            out.append(Attempt(False, _classify(exc), (time.perf_counter() - t0) * 1000, f"{type(exc).__name__}:{exc}"))
            try:
                conn.close()
            except Exception:
                pass
            try:
                conn = http.client.HTTPConnection(host, port, timeout=3)
            except Exception:
                break
    try:
        conn.close()
    except Exception:
        pass
    return out


def _run_cell(
    *,
    server: str,
    client: str,
    addr: str,
    mode: str,
    port: int,
    n: int,
) -> Cell:
    cell = Cell(server=server, client=client, addr=addr, mode=mode, port=port)
    if mode == "keepalive-session":
        for a in _client_keepalive_session(addr, port, n):
            cell.add(a)
        return cell
    for _ in range(n):
        if client == "http.client":
            a = _client_http_client(addr, port, keepalive=(mode == "keepalive-header"))
        else:
            a = _client_urllib(addr, port, keepalive=(mode == "keepalive-header"))
        cell.add(a)
    return cell


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="attempts per cell")
    ap.add_argument("--out", type=Path, default=Path("data/dev/runtime_net_001_matrix.json"))
    args = ap.parse_args()

    env = {
        "proxies": {k: os.environ.get(k) for k in (
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        )},
        "localhost_resolution": [],
        "adguard_processes": [],
        "python_default_protocol": __import__("http.server", fromlist=["BaseHTTPRequestHandler"]).BaseHTTPRequestHandler.protocol_version,
    }
    try:
        for fam, _, _, _, sockaddr in socket.getaddrinfo("localhost", 80):
            env["localhost_resolution"].append({"family": int(fam), "addr": sockaddr[0]})
    except Exception as exc:  # noqa: BLE001
        env["localhost_resolution"] = [{"error": str(exc)}]

    cells: list[dict[str, Any]] = []
    servers_started: list[Any] = []

    # Python servers
    py_specs = [
        ("py-http10-close", HandlerHTTP10),
        ("py-http11-close", HandlerHTTP11Close),
        ("py-http11-keepalive", HandlerHTTP11KeepAlive),
    ]
    py_ports: dict[str, int] = {}
    for name, cls in py_specs:
        httpd, port, _ = _start_py(cls)
        servers_started.append(httpd)
        py_ports[name] = port
        time.sleep(0.05)

    # Node servers (optional)
    node_ports: dict[str, int] = {}
    node_procs: list[subprocess.Popen] = []
    try:
        p, port = _start_node(_NODE_CLOSE)
        node_procs.append(p)
        node_ports["node-close"] = port
        p2, port2 = _start_node(_NODE_KEEPALIVE)
        node_procs.append(p2)
        node_ports["node-keepalive"] = port2
        time.sleep(0.1)
    except Exception as exc:  # noqa: BLE001
        env["node_error"] = str(exc)

    addrs = ["127.0.0.1", "localhost"]
    # ::1 only if we also bind IPv6 — our servers bind 127.0.0.1 only, so ::1 should be refused.
    # Still measure localhost (may prefer ::1 then fail over — or fail).

    combos: list[tuple[str, int, str]] = []
    for name, port in py_ports.items():
        combos.append((name, port, "new-connection"))
        if "keepalive" in name:
            combos.append((name, port, "keepalive-session"))
    for name, port in node_ports.items():
        combos.append((name, port, "new-connection"))
        if "keepalive" in name:
            combos.append((name, port, "keepalive-session"))

    for server, port, mode in combos:
        for addr in addrs:
            for client in ("http.client", "urllib"):
                if mode == "keepalive-session" and client != "http.client":
                    continue
                cell = _run_cell(
                    server=server, client=client, addr=addr, mode=mode, port=port, n=args.n
                )
                cells.append(cell.summary())
                print(
                    f"{server:22} {client:12} {addr:11} {mode:18} "
                    f"ok={cell.success}/{cell.attempts} reset={cell.reset} "
                    f"refused={cell.refused} other={cell.other}",
                    flush=True,
                )

    # Cleanup
    for httpd in servers_started:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass
    for p in node_procs:
        try:
            p.terminate()
            p.wait(timeout=2)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass

    report = {
        "task": "RUNTIME-NET-001",
        "n_per_cell": args.n,
        "env": env,
        "cells": cells,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {args.out}", flush=True)

    # Highlight worst new-connection cells
    new_cells = [c for c in cells if c["mode"] == "new-connection"]
    new_cells.sort(key=lambda c: c["reset_rate"], reverse=True)
    print("\nTop reset rates (new-connection):")
    for c in new_cells[:8]:
        print(
            f"  {c['reset_rate']:.0%} reset  {c['server']} / {c['client']} / {c['addr']}  "
            f"({c['reset']}/{c['attempts']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
