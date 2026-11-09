"""Time GET /v1/world/history on a fixture root, by phase and over HTTP.

  python scripts/world_history_benchmark.py breakdown --root SAI_ROOT
  python scripts/world_history_benchmark.py http --base http://127.0.0.1:PORT --runs 5 --out FILE

`breakdown` runs the handler's steps in this process, one at a time, on the
root's stored snapshots. It only reads: today's snapshot must already exist.
`http` asks a running runtime, prints time and size per run (wire and decoded), and writes the
sorted snapshot list of the last run to FILE, so two runs can be compared.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
import types
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WS = "workspace.local-default"
ORIGIN = "http://localhost:5173"  # a header the runtime's origin check accepts; nothing connects to it


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def breakdown(root: Path) -> dict:
    os.environ["SAI_ROOT"] = str(root)
    os.environ["SAI_REQUIRE_ISOLATED_ROOT"] = "1"
    from sai.models.secrets import scrub_secrets
    from sai.runtime import versions
    from sai.runtime.safe_source import outward

    shelves = root / "data" / "knowledge" / "workspace" / WS / "library" / "shelves.jsonl"
    core = types.SimpleNamespace(library=types.SimpleNamespace(file=str(shelves)), workspace_id=WS,
                                 world_graph=types.SimpleNamespace(build=lambda: (_ for _ in ()).throw(
                                     SystemExit("today's snapshot is missing; breakdown only reads"))))
    out: dict = {"file_bytes": (shelves.parent / "world_snapshots.jsonl").stat().st_size}
    t = time.perf_counter()
    versions.ensure_today_snapshot(core)
    out["ensure_today_snapshot_ms"] = _ms(t)
    t = time.perf_counter()
    rows = versions.history(core, "")
    out["history_ms"] = _ms(t)
    out["snapshots"] = len(rows)
    payload = {"ok": True, "snapshots": rows}
    t = time.perf_counter()
    scrubbed = scrub_secrets(payload)
    out["scrub_secrets_ms"] = _ms(t)
    t = time.perf_counter()
    safe = outward(scrubbed)
    out["outward_ms"] = _ms(t)
    t = time.perf_counter()
    body = json.dumps(safe, ensure_ascii=False, default=str).encode("utf-8")
    out["json_dumps_ms"] = _ms(t)
    out["body_bytes"] = len(body)
    t = time.perf_counter()
    out["gzip_bytes"] = len(gzip.compress(body, compresslevel=6))
    out["gzip_ms"] = _ms(t)
    return out


def http(base: str, runs: int, out: Path | None) -> list[dict]:
    # The route writes today's snapshot, so never aim it at the Owner runtime.
    if urllib.parse.urlsplit(base).port in (8787, 80, 443, None):
        raise SystemExit(f"refusing {base}: point --base at an isolated runtime")
    results, body = [], b""
    for _ in range(runs):
        # Asks for gzip the way a browser does; `bytes` is what crossed the wire.
        req = urllib.request.Request(base.rstrip("/") + "/v1/world/history",
                                     headers={"Origin": ORIGIN, "Accept-Encoding": "gzip"})
        t = time.perf_counter()
        with urllib.request.urlopen(req, timeout=600) as resp:
            wire = resp.read()
            status = resp.status
            body = gzip.decompress(wire) if resp.headers.get("Content-Encoding") == "gzip" else wire
        results.append({"status": status, "ms": _ms(t), "bytes": len(wire), "json_bytes": len(body)})
    snapshots = sorted(json.loads(body)["snapshots"], key=lambda s: s["date"])
    canonical = json.dumps(snapshots, ensure_ascii=False, sort_keys=True).encode("utf-8")
    results.append({"snapshots": len(snapshots), "content_sha256": hashlib.sha256(canonical).hexdigest()[:16]})
    if out:
        out.write_bytes(canonical)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("breakdown")
    b.add_argument("--root", required=True, type=Path)
    h = sub.add_parser("http")
    h.add_argument("--base", required=True)
    h.add_argument("--runs", type=int, default=5)
    h.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.cmd == "breakdown":
        print(json.dumps(breakdown(args.root.resolve())))
    else:
        for row in http(args.base, args.runs, args.out):
            print(json.dumps(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
