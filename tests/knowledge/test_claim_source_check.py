from __future__ import annotations

import json
import shutil
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.knowledge.ingestion.normalize import content_sha256
from sai.knowledge.library import Library
from tests.knowledge.test_source_revisions import PAGES, WS, _drop, _region, _setup, _sid
from tests.test_runtime_chat_003b import make_pdf

_QUOTE = "The launch budget is 7300 dollars."


def _propose(store: ClaimStore, source_id: str, source_rev: str | None, text: str):
    return store.propose(
        text,
        [EvidenceRef(source_id=source_id, quote=_QUOTE, independence_key=source_id,
                     source_rev=source_rev, origin="essence")],
        [{"label": "SUPPORTED"}],
    )


def _counts(claim):
    return (claim.support_count, claim.quote_only_count, claim.mismatch_count, claim.counter_count)


def _ops(store: ClaimStore) -> bytes:
    return store.file.read_bytes()


def _serve(monkeypatch, core):
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    from http.server import ThreadingHTTPServer

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _get(url: str):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return resp.status, json.loads(resp.read())


def test_recorded_hash_is_the_normalized_sha256_and_a_match_is_current(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    text = (tmp_path / "s" / item["run_id"] / "normalized.txt").read_text(encoding="utf-8")
    stored = library.page(sid)["content_hash"]
    assert stored == content_sha256(text) and len(stored) == 64
    store = ClaimStore.for_library(library)
    claim = _propose(store, sid, stored, "預算寫的是 7300 美元。")
    ops = _ops(store)
    again = store.list(scope="library")
    assert _ops(store) == ops
    check = again[0].support[0].source_check
    assert check.state == "current" and check.reason is None
    assert again[0].support[0].ref.source_rev == stored
    assert _counts(again[0]) == _counts(claim)


def test_a_newer_revision_needs_review_counts_stay_and_the_get_writes_nothing(tmp_path: Path, monkeypatch):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    stored = library.page(sid)["content_hash"]
    store = ClaimStore.for_library(library)
    claim = _propose(store, sid, stored, "預算寫的是 7300 美元。")
    ops = _ops(store)
    counts = _counts(claim)
    core = SimpleNamespace(library=library, workspace_id=WS)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, before = _get(f"{base}/v1/claims?scope=library")
        assert status == 200 and _ops(store) == ops
        body = before["claims"][0]["support"][0]
        assert body["source_check"] == {"state": "current", "reason": None}
        assert (before["claims"][0]["support_count"], before["claims"][0]["quote_only_count"],
                before["claims"][0]["mismatch_count"], before["claims"][0]["counter_count"]) == counts
        _drop(service, {"d/report.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})
        status, after = _get(f"{base}/v1/claims?scope=library")
        assert status == 200 and _ops(store) == ops
        revised = after["claims"][0]
        assert revised["support"][0]["source_check"] == {"state": "needs_review", "reason": "not_latest"}
        assert revised["support"][0]["ref"]["source_rev"] == stored
        assert (revised["support_count"], revised["quote_only_count"],
                revised["mismatch_count"], revised["counter_count"]) == counts
        one = _get(f"{base}/v1/claims/{claim.id}")
        assert one[0] == 200
        assert one[1]["claim"]["support"][0]["source_check"]["reason"] == "not_latest"
        assert _ops(store) == ops
    finally:
        httpd.shutdown()


def test_title_and_region_move_do_not_need_review(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    stored = library.page(sid)["content_hash"]
    store = ClaimStore.for_library(library)
    claim = _propose(store, sid, stored, "預算寫的是 7300 美元。")
    ops = _ops(store)
    counts = _counts(claim)
    library.rename(sid, "季度報告")
    listed = store.list(scope="library")
    assert library.page(sid)["content_hash"] == stored
    assert listed[0].support[0].source_check.state == "current"
    assert _counts(listed[0]) == counts and _ops(store) == ops
    library.move_to_region(sid, _region(library, "財務"))
    listed = store.list(scope="library")
    assert library.page(sid)["content_hash"] == stored
    assert listed[0].support[0].source_check.state == "current"
    assert listed[0].support[0].source_check.reason is None
    assert _counts(listed[0]) == counts and _ops(store) == ops


def test_a_different_hash_needs_review_while_that_version_is_latest(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    stored = library.page(sid)["content_hash"]
    store = ClaimStore.for_library(library)
    claim = _propose(store, sid, "0" * 64, "記錄的雜湊和檔案不同。")
    ops = _ops(store)
    counts = _counts(claim)
    listed = store.list(scope="library")
    assert listed[0].support[0].source_check.state == "needs_review"
    assert listed[0].support[0].source_check.reason == "hash_mismatch"
    assert listed[0].support[0].ref.source_rev == "0" * 64
    assert stored != "0" * 64
    assert _counts(listed[0]) == counts and _ops(store) == ops


def test_a_newer_revision_outranks_a_hash_difference(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    store = ClaimStore.for_library(library)
    _propose(store, sid, "0" * 64, "舊版雜湊也對不上。")
    assert store.list(scope="library")[0].support[0].source_check.reason == "hash_mismatch"
    _drop(service, {"d/report.pdf": make_pdf(PAGES[:2] + ["The launch budget is 9100 dollars."])})
    ops = _ops(store)
    listed = store.list(scope="library")
    assert listed[0].support[0].source_check.reason == "not_latest"
    assert _ops(store) == ops


def test_withdraw_marks_the_source_missing_and_writes_nothing(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    stored = library.page(sid)["content_hash"]
    store = ClaimStore.for_library(library)
    claim = _propose(store, sid, stored, "下架之後這份來源不在檔案庫。")
    ops = _ops(store)
    counts = _counts(claim)
    listed = next(c for c in store.list(scope="library") if c.id == claim.id)
    assert listed.support[0].source_check.state == "current"
    assert library.withdraw(sid, reason="removed") is not None
    assert library.page(sid) is None
    again = next(c for c in store.list(scope="library") if c.id == claim.id)
    check = again.support[0].source_check
    assert check.state == "needs_review" and check.reason == "source_missing"
    assert again.support[0].ref.source_rev == stored
    assert again.status == claim.status
    assert _counts(again) == counts and _ops(store) == ops


def test_a_missing_source_needs_review_and_an_empty_revision_is_unknown(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"d/report.pdf": make_pdf(PAGES)})["d/report.pdf"]
    sid = _sid(item)
    stored = library.page(sid)["content_hash"]
    store = ClaimStore.for_library(library)
    gone = _propose(store, sid, stored, "來源後來不見了。")
    counts = _counts(gone)
    ops = _ops(store)
    shutil.rmtree(tmp_path / "s" / item["run_id"])
    library = Library(WS, root=tmp_path / "k", staging_root=tmp_path / "s")
    store = ClaimStore.for_library(library)
    listed = store.list(scope="library")
    assert listed[0].support[0].source_check.state == "needs_review"
    assert listed[0].support[0].source_check.reason == "source_missing"
    assert _counts(listed[0]) == counts and _ops(store) == ops

    blank = _propose(store, "source.missing", None, "沒有記下來源版本。")
    ops = _ops(store)
    found = next(c for c in store.list(scope="library") if c.id == blank.id)
    assert found.support[0].source_check.state == "unknown"
    assert found.support[0].source_check.reason is None
    assert found.support[0].ref.source_rev is None
    assert _counts(found) == _counts(blank) and _ops(store) == ops
    empty = _propose(store, "source.missing", "", "版本欄是空字串。")
    assert empty.support[0].source_check.state == "unknown"
    assert empty.support[0].source_check.reason is None


def test_one_listing_reads_the_shelves_as_often_for_any_number_of_quotes_and_checks_each_as_before(
    tmp_path: Path, monkeypatch
):
    from sai.knowledge import library as library_module
    from sai.knowledge.claims import derive_source_check

    library, service = _setup(tmp_path)
    items = _drop(service, {"d/a.pdf": make_pdf(PAGES), "d/b.pdf": make_pdf(PAGES[:2] + ["Other text."])})
    sids = [_sid(items["d/a.pdf"]), _sid(items["d/b.pdf"])]
    store = ClaimStore.for_library(library)
    refs = [
        EvidenceRef(
            source_id=sid,
            quote=_QUOTE,
            independence_key=sid,
            origin="essence",
            source_rev=library.page(sid)["content_hash"],
        )
        for sid in sids
    ]
    store.propose("兩份來源都寫了預算。", refs, [{"label": "SUPPORTED"}] * len(refs))
    library.withdraw(sids[1], reason="removed")
    store.list(scope="library")

    reads: list[Path] = []
    real = library_module.read_jsonl_safe

    def counted(path, *args, **kwargs):
        reads.append(Path(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(library_module, "read_jsonl_safe", counted)
    listed = store.list(scope="library")
    # Once for the list, and three times to ask which files are Personal (ADR-156).
    assert reads.count(library.file) == 4
    store.propose("第二條也寫了預算。", refs, [{"label": "SUPPORTED"}] * len(refs))
    reads.clear()
    assert len(store.list(scope="library")) == 2 and reads.count(library.file) == 4
    monkeypatch.setattr(library_module, "read_jsonl_safe", real)
    views = listed[0].support
    assert [v.source_check for v in views] == [
        derive_source_check(library, v.ref.source_id, v.ref.source_rev) for v in views
    ]
    assert [v.source_check.reason for v in views] == [None, "source_missing"]
