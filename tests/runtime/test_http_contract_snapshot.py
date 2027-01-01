"""HTTP contract snapshot: every route the runtime serves, and what a fixed set of requests gets back.

Moving routes between modules must not change a status code or a response key. Each request
below runs against one isolated runtime (temp data root, MOCK model, no network); the status and
the JSON key shape of each answer, with every value reduced to its type, must equal
http_contract_snapshot.json byte for byte. Regenerate after an intended contract change:

    python tests/runtime/test_http_contract_snapshot.py --write
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SNAPSHOT = Path(__file__).with_name("http_contract_snapshot.json")
WRITE = os.environ.get("SAI_CONTRACT_SNAPSHOT_WRITE") == "1"
ORIGIN = "http://localhost:5173"
# Keep DAY in a finished week: inside the current week, weekly's latest_ended_week turns from null to str.
DAY = "2026-12-11"

# Served but not called here, with the reason; they stay in the route list.
UNPROBED = {
    "GET /v1/events?stream=jobs": "server-sent events, the stream never ends",
    "POST /v1/providers/check-all": "starts a background sweep that keeps calling providers",
}

# Real routes whose probe still answers exactly like an unknown path of the same method, so a deleted branch
# goes unseen. Each needs data that only a model run or a consented job creates.
FALLS_THROUGH = {
    "GET /v1/library/grants/g-missing": "a grant needs a reorganize preview with a provider and sources",
    "POST /v1/library/grants/g-missing/revoke": "a grant needs a reorganize preview with a provider and sources",
    "POST /v1/library/auto-growth/retry": "only a source whose automatic growth failed can be retried",
    "POST /v1/library/jobs": "a library job needs a grant",
    "GET /v1/library/jobs/j-missing": "a library job needs a grant",
    "POST /v1/library/jobs/j-missing/cancel": "a library job needs a grant",
    "POST /v1/library/jobs/j-missing/retry": "a library job needs a grant",
    "GET /v1/claims/contradiction-check/jobs/j-missing": "a check job calls the model under a consent",
    "POST /v1/claims/contradiction-check/jobs/j-missing/cancel": "a check job calls the model under a consent",
    "GET /v1/context/limit-marks/r-missing": "a marking run calls the model under a consent",
    "POST /v1/context/limit-marks/r-missing/cancel": "a marking run calls the model under a consent",
    "POST /v1/runtime/shutdown": "without the process token it answers like an unknown path on purpose",
}

# List routes left empty, so the keys of their items are not pinned.
EMPTY_LISTS = {
    "GET /v1/library/proposals": "a proposal comes only from a reorganize job under a grant",
    "GET /v1/library/jobs": "a library job needs a grant",
    "GET /v1/research": "a research run calls a model and searches the web",
    "GET /v1/runs/{run}/hints": "a hint needs semantic search or the same clause in the Library",
    "GET /v1/world/links": "a link joins two regions through shared Knowledge; not seeded",
    "GET /v1/connectors/gdrive/status": "an import downloads from Google Drive",
}

SOURCE_ID = "source.contract"
REFINED_ID = "refined.contract"
HANDBOOK_ID, HANDBOOK_JOB = "hb_contract", "hbj_contract"
# Not a request: _contract writes the seeds of _seed here.
SEED: tuple[str, str, Any] = ("SEED", "", None)

# (method, path, JSON body or None). Order matters: the seeds create data the later requests read, a {name}
# in a path or body is an id CAPTURE took from an earlier answer, and every delete runs last.
REQUESTS: list[tuple[str, str, Any]] = [
    # Before any seed: today's letter counts what changed since the day began, down to the second.
    ("GET", "/v1/letter/today", None),
    SEED,
    ("POST", "/v1/context", {"title": "contract", "content": "snapshot seed"}),
    ("POST", "/v1/chat", {"input": "hello"}),
    ("POST", "/v1/collections", {"name": "contract"}),
    ("GET", "/v1/conversations/{thread}/messages", None),
    ("GET", "/v1/status", None),
    ("GET", "/v1/providers", None),
    ("GET", "/v1/providers/keys", None),
    ("GET", "/v1/providers/mock/models", None),
    ("GET", "/v1/settings/reflex", None),
    ("GET", "/v1/settings/read-now", None),
    ("GET", "/v1/settings/research-search", None),
    ("GET", "/v1/settings/data-skips", None),
    ("GET", "/v1/settings/mcp-read", None),
    ("GET", "/v1/first-run", None),
    ("GET", "/v1/data/erase", None),
    ("POST", "/v1/settings/reflex", {}),
    ("POST", "/v1/settings/read-now", {"youtube_model_transcript": False}),
    ("POST", "/v1/settings/research-search", {"workspace_allowed": False}),
    ("POST", "/v1/settings/mcp-read", {"allowed": False}),
    ("POST", "/v1/first-run", {"auto_organize": True, "provider": "mock", "egress_host": "local", "max_tokens": 1000}),
    ("POST", "/v1/data/erase", {"confirm": "no"}),
    ("POST", "/v1/providers/chain", {"order": "x"}),
    ("POST", "/v1/providers/keys", {"remove": "x"}),
    ("POST", "/v1/providers/nope/settings", {}),
    ("POST", "/v1/providers/nope/check", {}),
    ("POST", "/v1/providers/nope/login", {}),
    ("POST", "/v1/providers/nope/logout", {}),
    ("POST", "/v1/runtime/shutdown", {}),
    ("GET", "/v1/turns/contract-turn-0001", None),
    ("GET", "/v1/conversations", None),
    ("GET", "/v1/conversations/{thread}", None),
    ("POST", "/v1/conversations/{thread}/open", {}),
    ("PATCH", "/v1/conversations/{thread}", {"title": "contract"}),
    ("GET", "/v1/events", None),
    ("GET", "/v1/runs/{run}/summary", None),
    ("POST", "/v1/runs/{run}/outcome", {"outcome_type": "SUCCESS"}),
    ("GET", "/v1/runs/{run}/outcome", None),
    ("GET", "/v1/runs/{run}/hints", None),
    ("GET", "/v1/hints/weekly", None),
    ("POST", "/v1/hints/h-missing/feedback", {}),
    ("GET", "/v1/cognition/jobs", None),
    ("GET", "/v1/cognition/jobs/{cognition_job}", None),
    ("POST", "/v1/chat", {}),
    ("POST", "/v1/attachments", {}),
    ("GET", "/v1/attachments/a-missing", None),
    ("GET", "/v1/attachments/a-missing/preview", None),
    ("DELETE", "/v1/attachments/a-missing", None),
    ("PATCH", "/v1/context/{context}", {"title": "contract"}),
    ("POST", "/v1/context", {"metadata": "x"}),
    ("GET", "/v1/context/limit-marks", None),
    ("POST", "/v1/context/limit-marks", {}),
    ("GET", "/v1/context/limit-marks/r-missing", None),
    ("POST", "/v1/context/limit-marks/r-missing/cancel", {}),
    ("GET", "/v1/about-you", None),
    ("PUT", "/v1/about-you/note", {"markdown": "contract"}),
    ("PUT", "/v1/about-you/settings", {}),
    ("GET", "/v1/self/portrait", None),
    ("GET", "/v1/self/document", None),
    ("POST", "/v1/self/portrait/sections/s-missing", {}),
    ("POST", "/v1/self/portrait/sections/s-missing/proposal", {}),
    ("GET", "/v1/library", None),
    ("GET", "/v1/library/archive", None),
    ("POST", "/v1/library/archive", {"path": 1}),
    ("GET", "/v1/library/archive.zip", None),
    ("GET", "/v1/library/damaged-records", None),
    ("POST", "/v1/library/damaged-records", {}),
    ("GET", f"/v1/library/refined/{REFINED_ID}", None),
    ("POST", "/v1/library/refined/as-is", {}),
    ("GET", f"/v1/library/handbook?source_ids={SOURCE_ID}", None),
    ("GET", f"/v1/library/handbook/{HANDBOOK_ID}", None),
    ("GET", f"/v1/library/handbook/jobs/{HANDBOOK_JOB}", None),
    ("POST", "/v1/library/handbook", {}),
    ("POST", "/v1/library/handbook", {"source_ids": [SOURCE_ID]}),
    ("POST", f"/v1/library/handbook/{HANDBOOK_ID}/answers", {"answers": [{"question_id": "q_contract", "text": "x"}]}),
    ("GET", "/v1/library/sources", None),
    ("GET", f"/v1/library/sources/{SOURCE_ID}", None),
    ("GET", f"/v1/library/sources/{SOURCE_ID}/delete", None),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/delete", {}),
    ("GET", f"/v1/library/sources/{SOURCE_ID}/refine", None),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/refine", {}),
    ("GET", f"/v1/library/sources/{SOURCE_ID}/original", None),
    ("GET", f"/v1/library/sources/{SOURCE_ID}/text", None),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/region", {}),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/region", {"region_id": "{region}"}),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/title", {}),
    ("POST", f"/v1/library/sources/{SOURCE_ID}/aliases", {}),
    ("GET", "/v1/library/reorganize/preview", None),
    ("POST", "/v1/library/reorganize/ask-again", {}),
    ("GET", "/v1/library/auto-growth", None),
    ("GET", "/v1/library/auto-growth/state", None),
    ("POST", "/v1/library/auto-growth/retry", {"source_id": SOURCE_ID}),
    ("GET", "/v1/library/proposals", None),
    ("POST", "/v1/library/proposals/groups/accept", {"name": "nope"}),
    ("GET", "/v1/library/retrieval", None),
    ("POST", "/v1/library/retrieval/retry", {}),
    ("POST", "/v1/library/grants", {}),
    ("GET", "/v1/library/grants/g-missing", None),
    ("POST", "/v1/library/grants/g-missing/revoke", {}),
    ("GET", "/v1/library/jobs", None),
    ("POST", "/v1/library/jobs", {}),
    ("GET", "/v1/library/jobs/j-missing", None),
    ("POST", "/v1/library/jobs/j-missing/cancel", {}),
    ("POST", "/v1/library/jobs/j-missing/retry", {}),
    ("GET", "/v1/collections/{collection}", None),
    ("POST", "/v1/collections/{collection}/inventory", {}),
    ("POST", "/v1/collections/{collection}/confirm", {"routes": "x"}),
    ("POST", "/v1/collections/{collection}/reread", {}),
    ("POST", "/v1/collections/{collection}/read-images", {"vision_consent": []}),
    ("POST", "/v1/collections/c-missing/release", {}),
    ("POST", "/v1/collections/c-missing/activate", {}),
    ("GET", "/v1/collections/c-missing", None),
    ("POST", "/v1/knowledge/r-missing/activate", {}),
    ("GET", "/v1/claims", None),
    ("GET", "/v1/claims?scope=library", None),
    ("GET", "/v1/claims/{claim}", None),
    ("POST", "/v1/claims/{claim}/confirm", {}),
    ("GET", "/v1/claims/support-check", None),
    ("POST", "/v1/claims/support-check", {}),
    ("POST", "/v1/claims/support-check/jobs", {}),
    ("GET", "/v1/claims/contradiction-check/jobs/j-missing", None),
    ("POST", "/v1/claims/contradiction-check/jobs/j-missing/cancel", {}),
    ("GET", "/v1/essence?topic=x", None),
    ("POST", "/v1/essence", {}),
    ("GET", "/v1/research", None),
    ("GET", "/v1/research/r-missing", None),
    ("POST", "/v1/research/cancel", {}),
    ("POST", "/v1/research/r-missing/claims/0/preview", {}),
    ("POST", "/v1/research/r-missing/claims/0/propose", {}),
    ("GET", "/v1/world/domains", None),
    ("GET", "/v1/world/graph", None),
    ("GET", "/v1/world/links", None),
    ("GET", "/v1/world/unknowns", None),
    ("GET", "/v1/world/districts", None),
    ("GET", "/v1/versions/v-missing", None),
    ("GET", "/v1/universe", None),
    ("POST", "/v1/world/placements", {}),
    ("PATCH", "/v1/world/domains/d-missing", {}),
    ("POST", "/v1/world/domains/{region}/reject", {}),
    ("PATCH", "/v1/world/placements/p-missing", {}),
    ("POST", "/v1/growth/candidates", {}),
    ("POST", "/v1/growth/candidates/c-missing/confirm", {"expected_revision": 0}),
    ("POST", "/v1/growth/candidates/c-missing/reject", {}),
    ("POST", "/v1/knowledge/merge", {}),
    ("GET", "/v1/knowledge/search?q=cash", None),
    ("GET", "/v1/reviews/weekly", None),
    ("POST", "/v1/reviews/weekly", {"week": "x"}),
    ("POST", "/v1/letter/answer", {}),
    ("GET", "/v1/changes", None),
    ("GET", "/v1/workspace/together", None),
    # The sandbox refuses egress, so none of these can reach Google.
    ("GET", "/v1/connectors/gdrive/status", None),
    ("GET", "/v1/connectors/gdrive/callback", None),
    ("POST", "/v1/connectors/gdrive/connect", {}),
    ("POST", "/v1/connectors/gdrive/picker", {}),
    ("POST", "/v1/connectors/gdrive/import", {"file_id": ""}),
    ("DELETE", "/v1/connectors/gdrive/connection", None),
    ("DELETE", f"/v1/library/refined/{REFINED_ID}", None),
    ("DELETE", "/v1/context/{context}", None),
    ("DELETE", "/v1/conversations/{thread}", None),
    ("DELETE", "/v1/data/erase", None),
    ("OPTIONS", "/v1/status", None),
    ("HEAD", "/v1/status", None),
    ("GET", "/v1/no-such-route", None),
    ("POST", "/v1/no-such-route", {}),
    ("PATCH", "/v1/no-such-route", {}),
    ("PUT", "/v1/no-such-route", {}),
    ("DELETE", "/v1/no-such-route", None),
]

# Request -> {id name: key path into its JSON answer}; the first 2xx answer that has the path sets the id.
CAPTURE: dict[str, dict[str, tuple[Any, ...]]] = {
    "POST /v1/context": {"context": ("item", "id")},
    "POST /v1/chat": {
        "thread": ("thread", "id"),
        "run": ("run_summary", "run_id"),
        "cognition_job": ("response", "metadata", "cognition", "job_id"),
    },
    "POST /v1/collections": {"collection": ("collection", "id")},
    "GET /v1/conversations/{thread}/messages": {"message": ("messages", 0, "id")},
    "GET /v1/claims?scope=library": {"claim": ("claims", 0, "id")},
}

_VOLATILE_KEY = re.compile(r"\d{4}-\d{2}-\d{2}|\d{6,}|(?=[0-9a-f]*\d)[0-9a-f]{8,}")


def shape(value: Any) -> Any:
    """Keys kept, values reduced to their type except an error code, kept as "=<code>" because clients branch
    on it; a key that is itself an id or a date becomes <key>."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key in sorted(value):
            name = "<key>" if _VOLATILE_KEY.search(str(key)) else str(key)
            item = value[key]
            merged = f"={item}" if key == "error" and isinstance(item, str) else shape(item)
            out[name] = merged if name not in out or out[name] == merged else _union(out[name], merged)
        return out
    if isinstance(value, list):
        seen = {json.dumps(shape(item), sort_keys=True) for item in value}
        return [json.loads(item) for item in sorted(seen)]
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if value is None:
        return "null"
    return "str"


def _union(a: Any, b: Any) -> Any:
    shapes = {
        json.dumps(x, sort_keys=True)
        for s in (a, b)
        for x in (s["<any of>"] if isinstance(s, dict) and "<any of>" in s else [s])
    }
    return {"<any of>": [json.loads(x) for x in sorted(shapes)]}


def route_literals() -> set[str]:
    found = set()
    for path in sorted((REPO / "sai" / "runtime").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("/v1/"):
                found.add(re.split(r"[{<(\[?]", node.value, maxsplit=1)[0])
    return found


def _call(base: str, method: str, path: str, body: Any) -> tuple[dict[str, Any], Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json", "Origin": ORIGIN}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, ctype, raw = resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        status, ctype, raw = exc.code, exc.headers.get("Content-Type", ""), exc.read()
    if "json" not in ctype:
        return {"status": status, "content_type": ctype.split(";")[0]}, None
    payload = json.loads(raw or b"null")
    return {"status": status, "body": shape(payload)}, payload


def _seed(core: Any, folder: Path) -> dict[str, str]:
    """A region, a Library source with its Knowledge bundle, its refined document, a claim on it: no
    route makes them without a model or an upload. Returns the ids REQUESTS refers to."""
    from sai.knowledge.claims import ClaimStore, EvidenceRef
    from sai.knowledge.models import Source, SourceKind
    from sai.runtime import refine as refine_mod
    from sai.runtime.domain_candidate import DomainObservation, SupportKind
    from tests.test_living_004r1 import build_workspace

    original = folder / "contract.txt"
    original.write_text("Cash flow comes before profit.", encoding="utf-8")
    build_workspace(
        core.knowledge.root, sources={SOURCE_ID: ("contract", "Cash flow comes before profit.")}, concepts=[]
    )
    core.knowledge.reload()
    core.library.add(Source(id=SOURCE_ID, source_kind=SourceKind.ARTICLE, title="contract", uri=str(original)))
    refined = refine_mod.store_file(core.library)
    refined.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "type": "result",
        "source_id": SOURCE_ID,
        "result": {"id": REFINED_ID, "source_id": SOURCE_ID, "body": {"paragraphs": [{"text": "x"}]}},
    }
    refined.write_text(json.dumps(row) + "\n", encoding="utf-8")
    _seed_handbook(core.library)
    ClaimStore.for_library(core.library).propose(
        "Cash flow comes first.",
        [
            EvidenceRef(
                source_id=SOURCE_ID,
                quote="Cash flow comes before profit.",
                independence_key=SOURCE_ID,
                source_rev="rev-1",
                origin="essence",
            )
        ],
        [{"label": "SUPPORTED"}],
    )
    region = core.domain_candidates.form_or_reinforce(
        workspace_id=core.workspace_id,
        label="contract",
        observation=DomainObservation(
            support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="form:contract", explicit_user_named=True
        ),
    )
    return {"region": region.id}


def _seed_handbook(library: Any) -> None:
    from sai.runtime import handbook_store as store

    target = {"key": f"sources:{SOURCE_ID}", "language": "zh-TW", "subject": "x"}
    quote = {"by": "source", "source_id": SOURCE_ID, "segment_id": "segment.1", "page": 1, "quote": "x", "context": "x", "lead_in": "x"}  # fmt: skip
    mine = {"by": "person", "question_id": "q_contract", "quote": "x"}
    refused = {"passage_id": "p1", "source_id": SOURCE_ID, "quote": "x", "reason": "not_verbatim"}
    source = {
        "id": SOURCE_ID,
        "title": "x",
        "content_hash": "x",
        "chars_total": 1,
        "chars_read": 1,
        "shown": "whole",
        "cited": 1,
    }
    call = {"step": "write", "model": "x", "error": None, "input": 1, "output": 1, "ms": 1}
    store.append(library, store.JOBS, {
        **target, "id": HANDBOOK_JOB, "state": "DONE", "step": None, "done": 4, "total": 4, "error": None,
        "handbook_id": HANDBOOK_ID, "status": "PARTIAL", "provider": "x", "scope": "x", "created_at": "x", "sent": None,
        "lost": {"review": "TIMEOUT"}, "calls": [call],
    })  # fmt: skip
    store.append(library, store.BOOKS, {
        **target, "type": "handbook", "id": HANDBOOK_ID, "job_id": HANDBOOK_JOB, "version": 1, "pipeline": "handbook/1",
        "status": "PARTIAL", "reasons": [{"code": "step_lost", "step": "review", "reason": "TIMEOUT"}], "body": "x",
        "passages": [{"id": "p1", "block": 1, "kind": "text", "text": "x", "marks": ["quotes_source"], "citations": [quote, mine]}],
        "sources": [source], "not_used": [{"id": SOURCE_ID, "title": "x", "reason": "no_passage", "detail": None}],
        "questions": [{"id": "q_contract", "text": "x"}],
        "answers": [{"question_id": "q_contract", "question": "x", "text": "x", "used": 1}],
        "quote_check": {"total": 1, "verbatim": 0, "rejected": [refused]}, "claims": 0, "provider": "x", "models": ["x"],
        "calls": 1, "tokens": {"input": 1, "output": 1},
    })  # fmt: skip


@pytest.fixture()
def runtime(monkeypatch, tmp_path: Path) -> Iterator[tuple[str, Callable[[], dict[str, str]]]]:
    from sai.runtime import server as srv
    from sai.runtime import stream

    # The event publisher is process-wide; events another test left in it would reach /v1/chat and /v1/events.
    stream.reset_default_publisher_for_tests()
    core = srv._build_core(prefer_mock=True)
    # Probe every provider now: a background probe still running would make "available" null in one run, a bool
    # in the next.
    for name, provider in core.router.providers.items():
        core.router._probe(name, provider)
    monkeypatch.setattr(srv, "_CORE", core)
    handler, answers = srv.SaiRuntimeHandler, []
    one, only = handler.handle_one_request, handler.send_response_only

    def handle_one_request(self: Any) -> None:
        self.codes = []
        one(self)
        if self.raw_requestline:
            answers.append((self.raw_requestline, self.codes))

    def send_response_only(self: Any, code: int, message: str | None = None) -> None:
        self.codes += [code] if code >= 200 else []
        only(self, code, message)

    monkeypatch.setattr(handler, "handle_one_request", handle_one_request)
    monkeypatch.setattr(handler, "send_response_only", send_response_only)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", lambda: _seed(core, tmp_path)
    finally:
        httpd.shutdown()
        httpd.server_close()
        stream.reset_default_publisher_for_tests()
    # A second answer to one request is what the next request on that connection reads.
    assert answers and not [a for a in answers if len(a[1]) != 1]


def _dig(payload: Any, keys: tuple[Any, ...]) -> Any:
    for key in keys:
        try:
            payload = payload[key]
        except (KeyError, IndexError, TypeError):
            return None
    return payload


def _fill(template: str, ids: dict[str, str]) -> str:
    for name, value in ids.items():
        template = template.replace("{" + name + "}", value)
    return template


def _contract(base: str, seed: Callable[[], dict[str, str]]) -> dict[str, Any]:
    ids: dict[str, str] = {}
    responses = []
    for method, template, body in REQUESTS:
        if method == "SEED":
            ids.update(seed())
            continue
        request = f"{method} {template}"
        sent = None if body is None else json.loads(_fill(json.dumps(body), ids))
        entry, payload = _call(base, method, _fill(template, ids), sent)
        entry["request"] = request
        if 200 <= entry["status"] < 300:
            for name, keys in CAPTURE.get(request, {}).items():
                found = _dig(payload, keys)
                if name not in ids and isinstance(found, str) and found:
                    ids[name] = found
        responses.append(entry)
    return {"unprobed": UNPROBED, "falls_through": FALLS_THROUGH, "empty_lists": EMPTY_LISTS, "responses": responses}


def test_no_probe_falls_through_unnoticed(runtime: tuple[str, Callable[[], dict[str, str]]]) -> None:
    """A probe that answers exactly like an unknown path proves nothing: deleting its branch would not change the
    snapshot. Only the unknown-path controls and the FALLS_THROUGH list may."""
    responses = _contract(*runtime)["responses"]
    unknown = {
        r["request"].split(" ")[0]: {k: v for k, v in r.items() if k != "request"}
        for r in responses
        if r["request"].endswith("/v1/no-such-route")
    }
    blind = sorted(
        r["request"]
        for r in responses
        if "/v1/no-such-route" not in r["request"]
        and r["request"] not in FALLS_THROUGH
        and {k: v for k, v in r.items() if k != "request"} == unknown.get(r["request"].split(" ")[0])
    )
    assert not blind, f"probes indistinguishable from an unknown route; seed real ids or list them: {blind}"
    stale = sorted(
        set(FALLS_THROUGH)
        - {
            r["request"]
            for r in responses
            if {k: v for k, v in r.items() if k != "request"} == unknown.get(r["request"].split(" ")[0])
        }
    )
    assert not stale, f"FALLS_THROUGH entries that now reach their route; remove them: {stale}"


def test_every_route_literal_is_probed() -> None:
    probed = {p.split("?")[0] for _m, p, _b in REQUESTS} | {r.split(" ", 1)[1].split("?")[0] for r in UNPROBED}
    missing = sorted(lit for lit in route_literals() if not any(p.startswith(lit) for p in probed))
    assert not missing, f"routes with no request in REQUESTS or UNPROBED: {missing}"


def test_http_contract_matches_snapshot(runtime: tuple[str, Callable[[], dict[str, str]]]) -> None:
    text = json.dumps(_contract(*runtime), indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if WRITE:
        SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
        return
    want = SNAPSHOT.read_text(encoding="utf-8")
    if text != want:
        import difflib

        diff = "".join(difflib.unified_diff(want.splitlines(True), text.splitlines(True), "snapshot", "now", n=2))
        pytest.fail(f"HTTP contract changed (regenerate with --write only if intended):\n{diff}", pytrace=False)


if __name__ == "__main__" and "--write" in sys.argv:
    os.environ["SAI_CONTRACT_SNAPSHOT_WRITE"] = "1"
    sys.exit(pytest.main([__file__, "-q", "-p", "no:randomly", "-p", "no:cacheprovider"]))
