"""The semantic support check of one region's claims (ADR-088, ADR-112 §6 and §13 item 1). The Owner starts it.

`preview` reads the claim store and the answering route and sends nothing: opening the region page or a review
never calls a model. `run` checks the consent against a fresh preview (ADR-085 point 2: purpose, the exact
evidence set, one provider and its model chain), then sends what ClaimStore.to_check selects in batches of
BATCH, one support.model_check call per batch, and writes its labels with ClaimStore.set_supports. Each batch is
read again right before its call and before the next model of the chain (`_unless_changed`), so it goes out as the data
stands then, without a source the person took away meanwhile (taken_away.py).

A call that brought no label failed. Its rows stay unchecked and are not sent again in this run. After an empty or
unreadable answer the next batches are still asked, so one batch a model cannot answer does not hold back the rest.
The same goes for an answer that names too many pairs. Any other failure stops the run, as does another host or an
import record that another program holds. Either way the check ends as failed, is kept, and says how many items are
`not_checked`. After a check without one label the next preview names the next service in the Settings order (`route`,
ADR-153).

The support check also asks which claims of the region say the same (claim_wordings.py, ADR-137) under the same consent.
Its first calls show the claims together and get back which ones may; the pairs named there join the rows to ask, at most
two rows a pair. What will be named is not known before, so the preview counts one row per claim shown, and a run never
makes more calls than its preview said: what is left waits for the next check. The result keeps one line per pair.

The contradiction check (`kind="contradictions"`) is the same flow over the pairs contradictions.to_ask selects;
each answer is written as counter evidence and its label.

`run` and `start` hold one running slot per region and kind: a second check sent while one runs gets 409.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timezone
from typing import Any

from sai.jsonl_store import append_jsonl_line
from sai.knowledge import contradictions
from sai.knowledge.claim_state import shown
from sai.knowledge.claim_wordings import NAME_SYSTEM, TOO_MANY, name_prompt, name_same, to_compare
from sai.knowledge.claims import Askable, ClaimError, ClaimStore
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.models.egress import egress_host, host_moved, stays_here
from sai.models.provider_chain import NOT_JSON
from sai.models.schema import ProviderErrorCode
from sai.runtime import support, understand

PURPOSE = understand.PURPOSE
BATCH = 10
FILE_NAME = "claim_checks.jsonl"
RESULT_VERSION = 1
SUPPORTS, NOT_SUPPORTED, OPPOSITE, UNCLEAR, NO_ANSWER = "supports", "not_supported", "opposite", "unclear", "no_answer"
SAME, DIFFERENT = "same", "different"
RUNNING, DONE, FAILED, CANCELLED = "running", "done", "failed", "cancelled"
CHANGED, HOST_CHANGED, BUSY = "changed", "host_changed", "collection_busy"
NO_LABEL = (ProviderErrorCode.EMPTY_ANSWER.value, NOT_JSON)


def _scope(evidence_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(evidence_ids)).encode("utf-8")).hexdigest()[:16]


def _batches(asked: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    return [asked[i:i + BATCH] for i in range(0, len(asked), BATCH)]


def _to_ask(store: ClaimStore, region_id: str, kind: str, asking: Askable | None = None) -> list[dict[str, Any]]:
    asking = asking or store.read_askable()
    if kind == "contradictions":
        return contradictions.to_ask(store, region_id, None, asking.claims)
    return [*store.to_check(region_id, None, asking), *store.wordings().to_ask(asking.claims, region_id)]


def _still_asked(
    store: ClaimStore, region_id: str, kind: str, rows: list[dict[str, Any]], named: Collection[str] = ()
) -> list[dict[str, Any]]:
    """The rows a model may still be asked about now, and those that the pairs `named` give to ask: read again, so what
    left the Library since is gone. The claims and their sources are read whole, the rest of the region is not compared
    again."""
    ids = {r["id"] for r in rows}
    if kind == "contradictions":
        return [r for r in contradictions.to_ask(store, region_id, rows) if r["id"] in ids]
    asking = store.read_askable()
    among = {r["wording"] for r in rows if "wording" in r}
    pairs = store.wordings().to_ask(asking.claims, region_id, among, named)
    return [*store.to_check(region_id, ids, asking), *(r for r in pairs if r["id"] in ids or r["wording"] in named)]


def _unless_changed(
    router: Any, agreed: dict[str, Any], is_as_sent: Callable[[], bool]
) -> Callable[[str | None], str | None]:
    """Stops the walk before a model when its host is not the agreed one, when what this call would send changed, or when
    an import record that says so cannot be read."""

    def problem(_model: str | None) -> str | None:
        if host_moved(router, agreed):
            return HOST_CHANGED
        try:
            return None if is_as_sent() else CHANGED
        except CollectionBusy:
            return BUSY

    return problem


def _same_rows(store: ClaimStore, region_id: str, kind: str, rows: list[dict[str, Any]]) -> Callable[[], bool]:
    """Whether each of these rows may still be asked, and would say the same."""

    def sent(some: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return [(r["id"], r["text"], r["citations"]) for r in some]

    return lambda: sent(_still_asked(store, region_id, kind, rows)) == sent(rows)


def _split(asked: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """The claims to show together, one {key: text} a call, and the rows to ask about."""
    return [r["together"] for r in asked if "together" in r], [r for r in asked if "together" not in r]


def _name(
    store: ClaimStore, router: Any, shown: dict[str, Any], own: dict[str, str], metadata: dict[str, Any] | None
) -> tuple[set[str], dict[str, Any] | None]:
    """One call that names which claims of `own` may say the same, kept in claim_wordings. Returns the pairs named and
    the call record, None when too few of the claims are left to compare."""

    def left() -> dict[str, str]:
        now = to_compare(store.askable(), shown["region_id"])
        return {key: text for key, text in now.items() if key in own}

    def same(named: dict[str, str]) -> Callable[[], bool]:
        return lambda: left() == named

    while len(own := left()) > 1:
        texts = list(own.values())
        groups, record = name_same(
            router,
            texts,
            provider=shown["provider"],
            models=shown["models"],
            purpose=PURPOSE,
            metadata=metadata,
            before=_unless_changed(router, shown, same(own)),
        )
        if record.get("error") == CHANGED:
            continue
        if record.get("error"):
            return set(), record
        model = record["answered_model"] or next(iter(shown["models"]), "")
        if not model:
            return set(), {**record, "error": "no_model_name"}
        return store.wordings().add_named(texts, groups, f"{shown['provider']}/{model}"), record
    return set(), None


def _went_out(record: dict[str, Any]) -> bool:
    """Whether a call left. A record without `attempts` is of a call that raised, and that may have left."""
    return bool(record.get("attempts", True))


def _items(rows: list[dict[str, Any]], lists: list[dict[str, str]]) -> int:
    """A quote, a pair or a claim to compare with the others is one item; a pair of wordings is two rows."""
    return len({r.get("wording") or r["id"] for r in rows}) + len({key for own in lists for key in own})


def _held_back(asking: Askable, region_id: str, kind: str) -> int:
    """How many claims of this region are left out. The support check counts only those that wait for an answer."""
    there = (c for c in asking.held if region_id in c.region_ids)
    waits = (c for c in there if kind != "support" or any(e.counted == "quote_only" for e in c.support))
    return len({c.fold_into or c.id for c in waits})


def _plan(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], region_id: str, kind: str = "support"
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not region_id:
        raise ClaimError("scope_required", 400)
    provider, model = route
    asking = store.read_askable()
    asked = _to_ask(store, region_id, kind, asking)
    lists = store.wordings().to_name(asking.claims, region_id) if kind == "support" else []
    models = ([model] if model else understand.support_models(router, provider)) if provider else []
    error = "no_model" if not provider else ("nothing_to_check" if not asked and not lists else None)
    shown_together = {key: text for own in lists for key, text in own.items()}
    longest = max(shown_together.values(), key=len, default="")
    unnamed = {"id": "0" * 16, "text": longest, "citations": [{"quote": longest}]}
    batches = _batches([*asked, *[unnamed] * len(shown_together)])
    # Sai has no price table (ADR-085 point 7): the estimate is in tokens, one per character of Sai's own
    # text plus the longest answers. A provider can add its own text to a call, so it is not an upper bound.
    tokens = sum(
        len(support.SUPPORT_SYSTEM) + len(support.model_prompt(b)) + support.MODEL_OUTPUT_TOKENS for b in batches
    ) + sum(len(NAME_SYSTEM) + len(name_prompt(list(own.values()))) + support.MODEL_OUTPUT_TOKENS for own in lists)
    view = {
        "ok": error is None,
        "error": error,
        "purpose": PURPOSE,
        "region_id": region_id,
        "provider": provider,
        "egress_host": egress_host(router, provider) if provider else None,
        "local": stays_here(router, provider),
        "models": models,
        "evidence": _items(asked, lists),
        "asked_again": sum(1 for r in asked if r.get("again")),
        "held_back": _held_back(asking, region_id, kind),
        "calls": len(lists) + len(batches),
        "tokens_est": tokens,
        "price": None,
        "scope": _scope([*(r["id"] for r in asked), *shown_together]),
    }
    return view, [*({"id": f"together-{n}", "together": own} for n, own in enumerate(lists)), *asked]


def preview(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], region_id: str, kind: str = "support"
) -> dict[str, Any]:
    """What a check would send and to whom; `calls` is the most it makes. Sends nothing."""
    return _plan(store, router, route, region_id, kind)[0]


def _consented(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], body: dict[str, Any], kind: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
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
    for field in ("provider", "egress_host", "models", "scope"):
        if consent.get(field) != shown[field]:
            raise ClaimError("consent_mismatch", 409, reason=f"{field}_changed")
    return shown, asked


def _outcome(checks: list[dict[str, Any]], model_label: str | None) -> str:
    if model_label is None:
        return NO_ANSWER
    label, _by = support.combine(checks, model_label)
    if label == support.ENTAILED:
        return SUPPORTS
    if label == support.CONTRADICTED:
        return OPPOSITE
    return UNCLEAR if model_label == support.NEUTRAL else NOT_SUPPORTED


def _result(row: dict[str, Any], model_label: str | None, kind: str) -> dict[str, Any]:
    claim_id = row["pair"][0] if kind == "contradictions" else row["claim_id"]
    return {"claim_id": claim_id, "text": row["text"], "quote": row["citations"][0]["quote"][:200],
            "model_label": model_label, "outcome": _outcome(row["support"]["checks"], model_label)}


def _path(store: ClaimStore):
    return store.file.with_name(FILE_NAME)


def _execute(
    store: ClaimStore,
    router: Any,
    route: tuple[str | None, str | None],
    region_id: str,
    shown: dict[str, Any],
    asked: list[dict[str, Any]],
    kind: str,
    progress: Callable[[int], None] | None = None,
    stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    provider, model = shown["provider"], route[1]
    metadata = {"extra_body": {"enable_thinking": False}} if understand.thinking_off(provider, model, router) else None
    write = contradictions.writer(store, store.library) if kind == "contradictions" else None
    results: list[dict[str, Any]] = []
    pairs: dict[frozenset[str], dict[str, Any]] = {}
    answered, error, unread, calls, cancelled = "", None, None, 0, False
    lists, asked = _split(asked)
    named = store.wordings().big_groups_of(asked)
    sent_ids: set[str] = set()
    unnamed = list(lists)
    settled: set[str] = set()  # the items of _items that have their answer
    planned = asked
    try:
        for own in lists:
            if stop and stop():
                cancelled = True
                break
            if progress:
                progress(calls)
            pairs_named, sent = _name(store, router, shown, own, metadata)
            calls += sent is not None and _went_out(sent)
            failed = sent and sent.get("error")
            if not failed:
                named |= pairs_named
                unnamed.remove(own)
            elif failed in (*NO_LABEL, TOO_MANY):
                unread = unread or failed
            else:
                error = failed
                break
        waiting = [] if error or cancelled else _still_asked(store, region_id, kind, asked, named)
        planned = [*asked, *waiting]
        while waiting and calls < shown["calls"]:
            if stop and stop():
                cancelled = True
                break
            batch, waiting = waiting[:BATCH], waiting[BATCH:]
            if progress:
                progress(calls)
            while True:
                labels, record = support.model_check(
                    router,
                    batch,
                    provider=provider,
                    models=shown["models"],
                    purpose=PURPOSE,
                    metadata=metadata,
                    before=_unless_changed(router, shown, _same_rows(store, region_id, kind, batch)),
                )
                if record.get("error") != CHANGED:
                    break
                batch = _still_asked(store, region_id, kind, batch)
                if not batch:
                    break
            if not batch:
                continue
            if not _went_out(record):
                error = record["error"]
                break
            calls += 1
            sent_ids |= {r["id"] for r in batch}
            if record.get("error") in NO_LABEL:
                unread = unread or record["error"]
            elif record.get("error"):
                error = record["error"]
                break
            name = record.get("answered_model") or model or (shown["models"][0] if shown["models"] else "")
            if not name:
                error = "no_model_name"
                break
            answered = name
            wordings = store.wordings()
            if not write:
                quotes = {r["id"]: labels[r["id"]] for r in batch if r["id"] in labels and not r.get("wording")}
                store.set_supports(quotes, f"{provider}/{name}", support.SUPPORT_VERSION)
            for row in batch:
                label = labels.get(row["id"])
                if row.get("wording"):
                    a, b = row["text"], row["citations"][0]["quote"]
                    if label:
                        wordings.add(a, b, label, f"{provider}/{name}")
                    same = wordings.same(a, b)
                    if same is not None:
                        settled.add(row["wording"])
                    elif label:
                        continue  # the other direction comes later, or waits for the next check
                    pairs[frozenset((a, b))] = {
                        "claim_id": row["claim_id"],
                        "text": a,
                        "quote": b[:200],
                        "model_label": label,
                        "outcome": NO_ANSWER if same is None else SAME if same else DIFFERENT,
                    }
                    continue
                if label and write:
                    write(row, label, f"{provider}/{name}")
                if label:
                    settled.add(row["id"])
                results.append(_result(row, label, kind))
            # `before` reads every batch again, so the whole rest is read only when an answer can settle other pairs, or
            # give the next one to ask.
            if any(r.get("wording") for r in batch):
                waiting = [r for r in _still_asked(store, region_id, kind, waiting, named) if r["id"] not in sent_ids]
    except CollectionBusy:
        error = BUSY
    results.extend(pairs.values())
    try:
        left = _still_asked(store, region_id, kind, asked, named)
    except CollectionBusy:
        left = [r for r in planned if (r.get("wording") or r["id"]) not in settled]
    if progress:
        progress(calls)
    row = {
        "v": RESULT_VERSION,
        "kind": kind,
        "region_id": region_id,
        "tenant_id": store.tenant_id,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": provider,
        "model": answered,
        "calls": calls,
        "planned_calls": shown["calls"],
        "asked": len(results),
        "labelled": sum(1 for r in results if r["model_label"]),
        "results": results,
        "error": error or unread,
        "not_checked": _items(left, unnamed),
        "cancelled": cancelled,
        "passed_over": _no_label_from(last(store, region_id, kind)),
    }
    if not (cancelled and calls == 0):
        append_jsonl_line(_path(store), json.dumps(row, ensure_ascii=False))
    return row


def run(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], body: dict[str, Any], kind: str = "support"
) -> dict[str, Any]:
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
INDEX_VERSION = 1
_index_lock = threading.Lock()


def _key(tenant_id: Any, kind: Any, region_id: Any) -> str:
    return f"{tenant_id}\t{kind}\t{region_id}"


def _scan(f, start: int, rows: dict[str, int]) -> int:
    f.seek(start)
    end = start
    for raw in f:
        if not raw.endswith(b"\n"):
            break
        try:
            row = json.loads(raw)
        except ValueError:
            row = None
        if isinstance(row, dict) and row.get("v") == RESULT_VERSION:
            rows[_key(row.get("tenant_id"), row.get("kind"), row.get("region_id"))] = end
        end += len(raw)
    return end


def _read_index(path) -> dict[str, Any] | None:
    try:
        idx = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (isinstance(idx, dict) and idx.get("v") == INDEX_VERSION and isinstance(idx.get("size"), int)
          and idx["size"] >= 0 and isinstance(idx.get("rows"), dict)
          and all(isinstance(o, int) and 0 <= o < idx["size"] for o in idx["rows"].values()))
    return idx if ok else None


def _index(store: ClaimStore, rebuild: bool = False) -> dict[str, int]:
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
                except OSError:
                    logging.getLogger(__name__).warning("claim check index not written", exc_info=True)
                    tmp.unlink(missing_ok=True)
        return idx["rows"]


def _row_at(store: ClaimStore, offset: int) -> dict[str, Any] | None:
    try:
        with _path(store).open("rb") as f:
            f.seek(offset)
            row = json.loads(f.readline())
    except (OSError, ValueError):
        return None
    return row if isinstance(row, dict) else None


def last(store: ClaimStore, region_id: str, kind: str = "support") -> dict[str, Any] | None:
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


def as_shown(store: ClaimStore, check: dict[str, Any] | None) -> dict[str, Any] | None:
    """A finished check without the lines that repeat a claim or a quote that a Personal file gave (ADR-156)."""
    if not check or not check.get("results"):
        return check
    out = {text[:200] for text in shown(store._load(), store.library).left_out}
    return {**check, "results": [r for r in check["results"] if out.isdisjoint((r["text"][:200], r["quote"][:200]))]}


def _no_label_from(row: dict[str, Any] | None) -> list[str]:
    """The services whose checks brought not one label, up to and with the finished check `row`. A label, or a check
    that ended without an error, empties the list; so does a check that had to start the order again."""
    if not row or row.get("labelled") or not (row.get("error") or row.get("cancelled")):
        return []
    provider, before = row.get("provider"), row.get("passed_over") or []
    own = [provider] if provider and row.get("error") in NO_LABEL else []
    return [*([] if provider in before else before), *own]


def route(store: ClaimStore, reorg: Any, region_id: str, kind: str = "support") -> tuple[str | None, str | None]:
    """(provider, model) the next check of this region would ask: the first service of the Settings order that did not
    just return a check without one label. When every service did, the order starts again."""
    passed = frozenset(_no_label_from(last(store, region_id, kind))) if region_id else frozenset()
    found = reorg.route(passed) if passed else (None, None)
    return found if found[0] else reorg.route()


_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()
KEEP_FINISHED = 20


def _view(job: dict[str, Any]) -> dict[str, Any]:
    end = job["ended"] if job["ended"] is not None else time.monotonic()
    return {"id": job["id"], "kind": job["kind"], "region_id": job["region_id"], "state": job["state"],
            "done": job["done"], "total": job["total"], "started_at": job["started_at"],
            "elapsed_s": int(end - job["started"]), "check": job["check"], "error": job["error"]}


def job(store: ClaimStore, job_id: str) -> dict[str, Any] | None:
    """The job's status, or None when it is not this store's job."""
    with _jobs_lock:
        found = _jobs.get(job_id)
        return _view(found) if found and found["file"] == str(store.file) else None


def _running(store: ClaimStore, region_id: str, kind: str) -> dict[str, Any] | None:
    return next((j for j in _jobs.values() if (j["file"], j["region_id"], j["kind"], j["state"]) ==
                 (str(store.file), region_id, kind, RUNNING)), None)


def running(store: ClaimStore, region_id: str, kind: str = "support") -> dict[str, Any] | None:
    with _jobs_lock:
        found = _running(store, region_id, kind)
        return _view(found) if found else None


def cancel(store: ClaimStore, job_id: str) -> dict[str, Any] | None:
    """Asks a running job to stop before its next call; the call in flight finishes and is kept. Returns the job's
    status, or None when it is not this store's job. A finished job is left as it is."""
    with _jobs_lock:
        found = _jobs.get(job_id)
        if not found or found["file"] != str(store.file):
            return None
        if found["state"] == RUNNING:
            found["cancel"] = True
        return _view(found)


def start(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], body: dict[str, Any], kind: str = "support"
) -> dict[str, Any]:
    """Checks the consent now (the same errors as `run`), then runs the check in a thread. One job per region and
    kind at a time."""
    item, shown, asked = _claim(store, router, route, body, kind)

    def work() -> None:
        try:
            _hold(item, store, router, route, shown, asked)
        except Exception:
            logging.getLogger(__name__).exception("claim check job failed")

    try:
        threading.Thread(target=work, name=f"claim-check-{item['id']}", daemon=True).start()
    except BaseException:
        _drop(item)
        raise
    with _jobs_lock:
        return _view(item)


def _claim(
    store: ClaimStore, router: Any, route: tuple[str | None, str | None], body: dict[str, Any], kind: str
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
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
    with _jobs_lock:
        found = _running(store, region_id, kind)
        if found:
            raise ClaimError("check_running", 409, job_id=found["id"])
        finished = [k for k, v in _jobs.items() if v["state"] != RUNNING]
        for key in finished[:max(0, len(finished) - KEEP_FINISHED)]:
            del _jobs[key]
        item: dict[str, Any] = {
            "id": uuid.uuid4().hex[:16],
            "file": str(store.file),
            "kind": kind,
            "region_id": region_id,
            "state": RUNNING,
            "done": 0,
            "total": 0,
            "started": time.monotonic(),
            "ended": None,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "check": None,
            "error": None,
            "cancel": False,
        }
        _jobs[item["id"]] = item
        return item


def _hold(
    item: dict[str, Any],
    store: ClaimStore,
    router: Any,
    route: tuple[str | None, str | None],
    shown: dict[str, Any],
    asked: list[dict[str, Any]],
) -> dict[str, Any]:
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
