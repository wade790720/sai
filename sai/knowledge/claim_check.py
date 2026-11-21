"""The semantic support check of one region's claims (ADR-088, ADR-112 §6 and §13 item 1). The Owner starts it.

`preview` reads the claim store and the answering route and sends nothing: opening the region page or a review
never calls a model. `run` checks the consent against a fresh preview (ADR-085 point 2: purpose, the exact
evidence set, one provider and its model chain), then sends what ClaimStore.to_check selects in batches of
BATCH, one support.model_check call per batch, and writes each label with ClaimStore.set_support.

The contradiction check (`kind="contradictions"`) is the same flow over the pairs contradictions.to_ask selects;
each answer is written as counter evidence and its label.

`start` runs the same check as a job in a thread, so the screen can show 「第 n／N 次」 from `job`. Every run
that sent something (or failed after trying) appends one versioned row to claim_checks.jsonl next to the claim store; `last` reads the
newest row of a region and kind through a small index (claim_checks.index.json), so the result is still there after
a reload and opening the region page never reads the whole log. `cancel` stops a job before its next call: the
batches already asked keep their answers, the rest are not sent.

`run` and `start` hold one running slot per region and kind: a second check sent while one runs gets 409.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sai.jsonl_store import append_jsonl_line
from sai.knowledge import contradictions
from sai.knowledge.claims import ClaimError, ClaimStore
from sai.runtime import support, understand

PURPOSE = understand.PURPOSE
#: Items per model call. Smaller calls answer sooner and let the screen count calls.
BATCH = 10
FILE_NAME = "claim_checks.jsonl"
#: Version of a claim_checks.jsonl row.
RESULT_VERSION = 1
#: What one asked item came to, for the result box: the label the claim now carries from this answer.
SUPPORTS, NOT_SUPPORTED, OPPOSITE, UNCLEAR, NO_ANSWER = "supports", "not_supported", "opposite", "unclear", "no_answer"
RUNNING, DONE, FAILED, CANCELLED = "running", "done", "failed", "cancelled"


def _scope(evidence_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()[:16]


def _batches(asked: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    return [asked[i:i + BATCH] for i in range(0, len(asked), BATCH)]


def _plan(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], region_id: str,
          kind: str = "support") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not region_id:
        raise ClaimError("scope_required", 400)
    provider, model = route
    asked = contradictions.to_ask(store, region_id) if kind == "contradictions" else store.to_check(region_id)
    models = ([model] if model else understand.support_models(router, provider)) if provider else []
    error = "no_model" if not provider else ("nothing_to_check" if not asked else None)
    batches = _batches(asked)
    # Sai has no price table (ADR-085 point 7): the estimate is in tokens, one per character, an upper bound.
    tokens = sum(len(support.SUPPORT_SYSTEM) + len(support.model_prompt(b)) + support.MODEL_OUTPUT_TOKENS
                 for b in batches)
    view = {"ok": error is None, "error": error, "purpose": PURPOSE, "region_id": region_id, "provider": provider,
            "models": models, "evidence": len(asked), "calls": len(batches), "tokens_est": tokens,
            "price": None, "scope": _scope([r["id"] for r in asked])}
    return view, asked


def preview(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], region_id: str,
            kind: str = "support") -> dict[str, Any]:
    """What a check would send and to whom. Sends nothing."""
    return _plan(store, router, route, region_id, kind)[0]


def _consented(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], body: dict[str, Any],
               kind: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    extra = sorted(set(body) - {"consent", "region_id"})
    if extra:
        raise ClaimError("field_not_allowed", 400, fields=extra)
    consent = body.get("consent")
    if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
        raise ClaimError("consent_required", 400)
    region_id = str(body.get("region_id") or "").strip()
    shown, asked = _plan(store, router, route, region_id, kind)
    if shown["error"]:
        raise ClaimError(shown["error"], 409)
    for field in ("provider", "models", "scope"):
        if consent.get(field) != shown[field]:
            raise ClaimError("consent_mismatch", 409, reason=f"{field}_changed")
    return shown, asked


def _outcome(checks: list[dict[str, Any]], model_label: Optional[str]) -> str:
    if model_label is None:
        return NO_ANSWER
    label, _by = support.combine(checks, model_label)
    if label == support.ENTAILED:
        return SUPPORTS
    if label == support.CONTRADICTED:
        return OPPOSITE
    return UNCLEAR if model_label == support.NEUTRAL else NOT_SUPPORTED


def _result(row: dict[str, Any], model_label: Optional[str], kind: str) -> dict[str, Any]:
    claim_id = row["pair"][0] if kind == "contradictions" else row["claim_id"]
    return {"claim_id": claim_id, "text": row["text"], "quote": row["citations"][0]["quote"][:200],
            "model_label": model_label, "outcome": _outcome(row["support"]["checks"], model_label)}


def _path(store: ClaimStore):
    return store.file.with_name(FILE_NAME)


def _execute(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], region_id: str,
             shown: dict[str, Any], asked: list[dict[str, Any]], kind: str,
             progress: Optional[Callable[[int], None]] = None,
             stop: Optional[Callable[[], bool]] = None) -> dict[str, Any]:
    """Sends the batches in order and writes each answer before the next call. A failed call, or `stop` true
    before a call, ends the run; answers already written stay. Appends the run's row and returns it."""
    provider, model = shown["provider"], route[1]
    metadata = {"extra_body": {"enable_thinking": False}} if understand.thinking_off(provider, model, router) else None
    write = contradictions.writer(store, store.library) if kind == "contradictions" else None
    results: list[dict[str, Any]] = []
    answered, error, calls, cancelled = "", None, 0, False
    for batch in _batches(asked):
        if stop and stop():
            cancelled = True
            break
        if progress:
            progress(calls)
        labels, record = support.model_check(router, batch, provider=provider, models=shown["models"],
                                             purpose=PURPOSE, metadata=metadata)
        calls += 1
        if record.get("error"):
            error = record["error"]
            break
        name = record.get("answered_model") or model or (shown["models"][0] if shown["models"] else "")
        if not name:
            error = "no_model_name"
            break
        answered = name
        for row in batch:
            label = labels.get(row["id"])
            if label and write:
                write(row, label, f"{provider}/{name}")
            elif label:
                store.set_support(row["id"], label, f"{provider}/{name}", support.SUPPORT_VERSION)
            results.append(_result(row, label, kind))
    if progress:
        progress(calls)
    row = {"v": RESULT_VERSION, "kind": kind, "region_id": region_id, "tenant_id": store.tenant_id,
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "provider": provider, "model": answered,
           "calls": calls, "planned_calls": shown["calls"], "asked": len(results),
           "labelled": sum(1 for r in results if r["model_label"]), "results": results, "error": error,
           "cancelled": cancelled}
    if not (cancelled and calls == 0):  # a cancel before any call must not replace the last real check
        append_jsonl_line(_path(store), json.dumps(row, ensure_ascii=False))
    return row


def run(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], body: dict[str, Any],
        kind: str = "support") -> dict[str, Any]:
    """The same check in the caller's thread. It holds the running slot of its region and kind, so it and `start`
    never ask the model about the same evidence twice."""
    item, shown, asked = _claim(store, router, route, body, kind)
    check = _hold(item, store, router, route, shown, asked)
    if check["error"]:
        raise ClaimError("model_failed", 502, reason=check["error"], asked=check["asked"])
    claims, integrity = store.read(region_id=item["region_id"])
    return {"ok": True, "provider": check["provider"], "model": check["model"], "asked": check["asked"],
            "labelled": check["labelled"], "claims": [c.model_dump(mode="json") for c in claims],
            "integrity": integrity, "check": check}


INDEX_NAME = "claim_checks.index.json"
#: Version of the index file; any other version, or a file that does not parse, is rebuilt from the log.
INDEX_VERSION = 1
_index_lock = threading.Lock()


def _key(tenant_id: Any, kind: Any, region_id: Any) -> str:
    return f"{tenant_id}\t{kind}\t{region_id}"


def _scan(f, start: int, rows: dict[str, int]) -> int:
    """Indexes each complete row from byte `start` on: the offset of the newest row per tenant, kind and region.
    Returns the end of the last complete line, so a torn tail is read again once the next append ends it."""
    f.seek(start)
    end = start
    for raw in f:
        if not raw.endswith(b"\n"):
            break
        try:
            row = json.loads(raw)
        except ValueError:
            row = None  # a malformed line is skipped, as read_jsonl_safe does
        if isinstance(row, dict) and row.get("v") == RESULT_VERSION:
            rows[_key(row.get("tenant_id"), row.get("kind"), row.get("region_id"))] = end
        end += len(raw)
    return end


def _read_index(path) -> Optional[dict[str, Any]]:
    try:
        idx = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (isinstance(idx, dict) and idx.get("v") == INDEX_VERSION and isinstance(idx.get("size"), int)
          and idx["size"] >= 0 and isinstance(idx.get("rows"), dict)
          and all(isinstance(o, int) and 0 <= o < idx["size"] for o in idx["rows"].values()))
    return idx if ok else None


def _index(store: ClaimStore, rebuild: bool = False) -> dict[str, int]:
    """The newest row's offset per tenant, kind and region, from claim_checks.index.json. Only the rows appended
    since the index was written are read; a missing or broken index, or a log shorter than it says, is rebuilt."""
    path = _path(store)
    index_path = path.with_name(INDEX_NAME)
    with _index_lock:
        try:
            f = path.open("rb")
        except FileNotFoundError:
            return {}
        with f:
            size = f.seek(0, 2)
            idx = None if rebuild else _read_index(index_path)
            if idx is None or idx["size"] > size:
                idx = {"v": INDEX_VERSION, "size": 0, "rows": {}}
            if idx["size"] < size or rebuild:
                idx["size"] = _scan(f, idx["size"], idx["rows"])
                tmp = index_path.with_name(f"{INDEX_NAME}.tmp{uuid.uuid4().hex[:8]}")
                try:
                    tmp.write_text(json.dumps(idx), encoding="utf-8")
                    os.replace(tmp, index_path)
                except OSError:  # the index is a cache: the next read scans again
                    logging.getLogger(__name__).warning("claim check index not written", exc_info=True)
                    tmp.unlink(missing_ok=True)
        return idx["rows"]


def _row_at(store: ClaimStore, offset: int) -> Optional[dict[str, Any]]:
    try:
        with _path(store).open("rb") as f:
            f.seek(offset)
            row = json.loads(f.readline())
    except (OSError, ValueError):
        return None
    return row if isinstance(row, dict) else None


def last(store: ClaimStore, region_id: str, kind: str = "support") -> Optional[dict[str, Any]]:
    """The newest finished check of this region and kind, or None. Reads one row through the index, not the log.
    Rows of an unknown version are skipped. An index that points at another row is rebuilt once."""
    key = _key(store.tenant_id, kind, region_id)
    for rebuild in (False, True):
        offset = _index(store, rebuild).get(key)
        if offset is None:
            return None
        row = _row_at(store, offset)
        if row and row.get("v") == RESULT_VERSION and \
                _key(row.get("tenant_id"), row.get("kind"), row.get("region_id")) == key:
            return row
    return None


# -- the job: the same run in a thread, with a status the screen polls ------------------------------------------

_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
#: Finished jobs kept for status reads. shortcut: jobs live in memory and a restart forgets a running one (its
#: answers already written stay, and `last` has every finished run); persist jobs if checks grow long.
KEEP_FINISHED = 20


def _view(job: dict[str, Any]) -> dict[str, Any]:
    end = job["ended"] if job["ended"] is not None else time.monotonic()
    return {"id": job["id"], "kind": job["kind"], "region_id": job["region_id"], "state": job["state"],
            "done": job["done"], "total": job["total"], "started_at": job["started_at"],
            "elapsed_s": int(end - job["started"]), "check": job["check"], "error": job["error"]}


def job(store: ClaimStore, job_id: str) -> Optional[dict[str, Any]]:
    """The job's status, or None when it is not this store's job."""
    with _jobs_lock:
        found = _jobs.get(job_id)
        return _view(found) if found and found["file"] == str(store.file) else None


def _running(store: ClaimStore, region_id: str, kind: str) -> Optional[dict[str, Any]]:
    """Call under _jobs_lock."""
    return next((j for j in _jobs.values() if (j["file"], j["region_id"], j["kind"], j["state"]) ==
                 (str(store.file), region_id, kind, RUNNING)), None)


def running(store: ClaimStore, region_id: str, kind: str = "support") -> Optional[dict[str, Any]]:
    with _jobs_lock:
        found = _running(store, region_id, kind)
        return _view(found) if found else None


def cancel(store: ClaimStore, job_id: str) -> Optional[dict[str, Any]]:
    """Asks a running job to stop before its next call; the call in flight finishes and is kept. Returns the job's
    status, or None when it is not this store's job. A finished job is left as it is."""
    with _jobs_lock:
        found = _jobs.get(job_id)
        if not found or found["file"] != str(store.file):
            return None
        if found["state"] == RUNNING:
            found["cancel"] = True
        return _view(found)


def start(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], body: dict[str, Any],
          kind: str = "support") -> dict[str, Any]:
    """Checks the consent now (the same errors as `run`), then runs the check in a thread. One job per region and
    kind at a time."""
    item, shown, asked = _claim(store, router, route, body, kind)

    def work() -> None:
        try:
            _hold(item, store, router, route, shown, asked)
        except Exception:  # noqa: BLE001 — the job reports the failure; the screen says so
            logging.getLogger(__name__).exception("claim check job failed")

    try:
        threading.Thread(target=work, name=f"claim-check-{item['id']}", daemon=True).start()
    except BaseException:
        _drop(item)
        raise
    with _jobs_lock:
        return _view(item)


def _claim(store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]], body: dict[str, Any],
           kind: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Takes the slot, then plans and checks the consent inside it: a plan built while another check of the region
    runs could hold the evidence that check is answering. A refused consent or an empty plan frees the slot."""
    region_id = str(body.get("region_id") or "").strip()
    if not region_id:
        raise ClaimError("scope_required", 400)
    item = _reserve(store, region_id, kind)
    try:
        shown, asked = _consented(store, router, route, body, kind)
    except BaseException:
        _drop(item)
        raise
    with _jobs_lock:
        item["total"] = shown["calls"]
    return item, shown, asked


def _drop(item: dict[str, Any]) -> None:
    with _jobs_lock:
        _jobs.pop(item["id"], None)


def _reserve(store: ClaimStore, region_id: str, kind: str) -> dict[str, Any]:
    """Takes the one running slot of this region and kind, or raises 409 check_running."""
    with _jobs_lock:
        found = _running(store, region_id, kind)
        if found:
            raise ClaimError("check_running", 409, job_id=found["id"])
        finished = [k for k, v in _jobs.items() if v["state"] != RUNNING]
        for key in finished[:max(0, len(finished) - KEEP_FINISHED)]:
            del _jobs[key]
        item = {"id": uuid.uuid4().hex[:16], "file": str(store.file), "kind": kind, "region_id": region_id,
                "state": RUNNING, "done": 0, "total": 0, "started": time.monotonic(), "ended": None,
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "check": None,
                "error": None, "cancel": False}
        _jobs[item["id"]] = item
        return item


def _hold(item: dict[str, Any], store: ClaimStore, router: Any, route: tuple[Optional[str], Optional[str]],
          shown: dict[str, Any], asked: list[dict[str, Any]]) -> dict[str, Any]:
    """Runs the check in the reserved slot and frees it with the outcome, also when the run raises."""
    def progress(done: int) -> None:
        with _jobs_lock:
            item["done"] = done

    def stop() -> bool:
        with _jobs_lock:
            return item["cancel"]

    check = None
    try:
        check = _execute(store, router, route, item["region_id"], shown, asked, item["kind"], progress, stop)
        return check
    finally:
        if check is None:
            state, error = FAILED, "failed"
        elif check["error"]:
            state, error = FAILED, "model_failed"
        else:
            state, error = (CANCELLED if check["cancelled"] else DONE), None
        with _jobs_lock:
            item.update(state=state, check=check, error=error, ended=time.monotonic())


__all__ = ["BATCH", "PURPOSE", "cancel", "job", "last", "preview", "run", "running", "start"]
