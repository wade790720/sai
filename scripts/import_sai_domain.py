"""Import a manifest of documents into the Library, then shelve each one for the Owner.

    python scripts/import_sai_domain.py --manifest docs/reports/2026-11-08-sai-340/manifest.json --port 8787
    python scripts/import_sai_domain.py --manifest <file> --check      # validate and scan, send nothing

It only calls routes that exist: a collection upload, release, and the Owner shelf move.
The manifest (version 1) lists entries {path, domain, topic[, label]} and optional
questions {q, expect}. A path is relative to the repo, absolute, or starts with ~/.
Exit codes: 0 done, 1 the runtime failed or refused, 2 the manifest or a file is bad
(nothing was sent). Run it twice and the second run sends nothing for unchanged files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple, Optional

REPO = Path(__file__).resolve().parents[1]
# The runtime accepts a read of an original only from a UI origin.
ORIGIN = "http://localhost:5173"
RUN_PREFIX = "source.ingest."

SECRET_RULES = {
    "openai_style_key": re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    "groq_key": re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    "tavily_key": re.compile(r"\btvly-[A-Za-z0-9_\-]{16,}"),
    "google_oauth_token": re.compile(r"\bya29\.[A-Za-z0-9_\-.]{20,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "credential_assignment": re.compile(
        r"(?i)(api[_-]?key|secret|passw(?:or)?d|token)\w*[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9_\-/+=.]{16,}"),
}


class Entry(NamedTuple):
    file: Path
    label: str
    domain: str
    topic: str
    given: str


class Failure(Exception):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


def _label(given: str) -> str:
    if Path(given).is_absolute():
        raise Failure(f"an absolute path needs a label: {given}", 2)
    return ("home/" + given[2:] if given.startswith("~/") else given).replace("\\", "/")


def load_manifest(manifest: Path, repo: Path = REPO) -> tuple[list[Entry], list[dict[str, str]]]:
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Failure(f"cannot read the manifest: {exc}", 2) from None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("entries"), list):
        raise Failure("the manifest needs version 1 and an entries list", 2)
    entries: list[Entry] = []
    for raw in data["entries"]:
        raw = raw if isinstance(raw, dict) else {}
        given, domain, topic = (str(raw.get(k) or "").strip() for k in ("path", "domain", "topic"))
        if not (given and domain and topic):
            raise Failure(f"every entry needs path, domain and topic: {raw}", 2)
        file = Path(given).expanduser()
        entries.append(Entry(file if file.is_absolute() else repo / file,
                             str(raw.get("label") or "").strip() or _label(given), domain, topic, given))
    seen: set[str] = set()
    for entry in entries:
        if entry.label.lower() in seen:
            raise Failure(f"two entries share the label {entry.label}", 2)
        seen.add(entry.label.lower())
    questions = []
    for raw in data.get("questions") or []:
        match = next((e for e in entries if e.given == raw.get("expect")), None)
        if not str(raw.get("q") or "").strip() or match is None:
            raise Failure(f"a question needs q and an expect that is an entry path: {raw}", 2)
        questions.append({"q": str(raw["q"]), "expect": match.label})
    missing = [e.given for e in entries if not e.file.is_file()]
    if missing:
        raise Failure("file not found: " + ", ".join(missing), 2)
    return entries, questions


def scan_secrets(entries: list[Entry]) -> list[tuple[str, str]]:
    """(label, rule name) for each file that matches a rule. Never the matched text."""
    hits = []
    for entry in entries:
        text = entry.file.read_bytes().decode("utf-8", errors="replace")
        hits += [(entry.label, name) for name, rule in SECRET_RULES.items() if rule.search(text)]
    return hits


def _request(base: str, method: str, path: str, body: Optional[bytes] = None,
             headers: Optional[dict[str, str]] = None) -> bytes:
    req = urllib.request.Request(base + path, data=body, method=method, headers={"Origin": ORIGIN, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise Failure(f"{method} {path} -> {exc.code} {exc.read()[:200].decode('utf-8', 'replace')}", 1) from None
    except urllib.error.URLError as exc:
        raise Failure(f"cannot reach the runtime at {base}: {exc.reason}", 1) from None


def api(base: str, method: str, path: str, body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    raw = None if body is None else json.dumps(body).encode()
    return json.loads(_request(base, method, path, raw, {"Content-Type": "application/json"}))


def already_imported(base: str, entries: list[Entry]) -> dict[str, str]:
    """label -> source id, for each entry whose exact bytes already sit on its own shelf."""
    found: dict[str, str] = {}
    listed: dict[str, list[dict[str, Any]]] = {}
    hashes: dict[str, Optional[str]] = {}
    for entry in entries:
        if entry.domain not in listed:
            listed[entry.domain] = api(base, "GET", "/v1/library/sources?domain=" + urllib.parse.quote(entry.domain))["sources"]
        want = hashlib.sha256(entry.file.read_bytes()).hexdigest()
        for source in listed[entry.domain]:
            if source["topic"] != entry.topic:
                continue
            sid = source["id"]
            if sid not in hashes:
                try:
                    hashes[sid] = hashlib.sha256(_request(base, "GET", f"/v1/library/sources/{urllib.parse.quote(sid, safe='')}/original")).hexdigest()
                except Failure:
                    hashes[sid] = None
            if hashes[sid] == want:
                found[entry.label] = sid
                break
    return found


def import_new(base: str, entries: list[Entry]) -> dict[str, str]:
    """Upload, release, then the Owner shelf move. Returns label -> source id."""
    cid = api(base, "POST", "/v1/collections", {"name": "Sai domain import"})["collection"]["id"]
    for entry in entries:
        _request(base, "POST", "/v1/attachments", entry.file.read_bytes(), {
            "Content-Type": "application/octet-stream", "X-Sai-Collection": cid,
            "X-Sai-Path": urllib.parse.quote(entry.label)})
    items = api(base, "POST", f"/v1/collections/{cid}/release", {})["collection"]["items"]
    # The triage guesses Personal from a file name or a first-person voice. The manifest is the Owner's call.
    waiting = [i["path"] for i in items if i["status"] == "STAGED" and not i.get("activated")]
    if waiting:
        api(base, "POST", f"/v1/collections/{cid}/confirm", {"routes": {p: "knowledge" for p in waiting}})
        api(base, "POST", f"/v1/collections/{cid}/activate", {})
    by_label = {i["original_path"]: i for i in api(base, "GET", f"/v1/collections/{cid}")["collection"]["items"]}
    bad = [f"{e.label} ({by_label.get(e.label, {}).get('reason') or by_label.get(e.label, {}).get('status') or 'missing'})"
           for e in entries if not by_label.get(e.label, {}).get("activated")]
    if bad:
        raise Failure("not activated: " + ", ".join(bad), 1)
    ids = {e.label: RUN_PREFIX + by_label[e.label]["run_id"] for e in entries}
    for entry in entries:  # after activation: promote shelves the source again as Sai
        api(base, "POST", f"/v1/library/sources/{urllib.parse.quote(ids[entry.label], safe='')}/shelf",
            {"domain": entry.domain, "topic": entry.topic})
    return ids


def verify(base: str, entries: list[Entry], ids: dict[str, str]) -> None:
    for entry in entries:
        page = api(base, "GET", f"/v1/library/sources/{urllib.parse.quote(ids[entry.label], safe='')}")["source"]
        if (page["by"], page["domain"], page["topic"]) != ("owner", entry.domain, entry.topic):
            raise Failure(f"{entry.label} is not shelved by the Owner on {entry.domain} / {entry.topic}", 1)
    for domain in sorted({e.domain for e in entries}):
        topics = next((d["topics"] for d in api(base, "GET", "/v1/library")["domains"] if d["domain"] == domain), [])
        print(f"{domain}: " + ", ".join(f"{t['topic']} {t['count']}" for t in topics))


def ask(base: str, questions: list[dict[str, str]], ids: dict[str, str]) -> None:
    name = {sid: label for label, sid in ids.items()}
    print("| question | expected | in top 5 | top 5 |\n|---|---|---|---|")
    for item in questions:
        found = api(base, "GET", "/v1/knowledge/search?q=" + urllib.parse.quote(item["q"]))["items"]
        top = list(dict.fromkeys(i["source_id"] for i in found))[:5]
        print(f"| {item['q']} | {item['expect']} | {'yes' if ids[item['expect']] in top else 'no'} | "
              + ", ".join(name.get(s, s) for s in top) + " |")


def run(args: argparse.Namespace) -> int:
    entries, questions = load_manifest(Path(args.manifest))
    hits = scan_secrets(entries)
    if hits:
        raise Failure("secret pattern found, nothing was sent: " + ", ".join(f"{label} ({rule})" for label, rule in hits), 2)
    print(f"manifest ok: {len(entries)} files scanned, 0 matched a secret rule")
    if args.check:
        return 0
    base = f"http://{args.host}:{args.port}"
    ids = already_imported(base, entries)
    todo = [e for e in entries if e.label not in ids]
    print(f"already imported: {len(ids)}, to import: {len(todo)}")
    if todo:
        ids |= import_new(base, todo)
    verify(base, entries, ids)
    if questions:
        ask(base, questions, ids)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--port", type=int, help="the runtime port; required unless --check")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--check", action="store_true", help="validate and scan only; send nothing")
    args = parser.parse_args(argv)
    if args.port is None and not args.check:
        parser.error("--port is required unless --check")
    try:
        return run(args)
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    raise SystemExit(main())
