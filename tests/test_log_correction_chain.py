"""DOCS-STATE-SYNC-001-VALIDATOR-FIX — supersession must clear only proven, declared fixes.

Fixtures are in-memory copies of the tracked log rows; nothing is written.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("verify_log_corrections", REPO / "scripts" / "verify_log_corrections.py")
vlc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vlc)

LOG, EXE = vlc.FILES
FIX, FIX02B, FIX02C = {LOG: 189, EXE: 152}, {LOG: 190, EXE: 153}, {LOG: 191, EXE: 154}


@pytest.fixture()
def rows():
    r = vlc.load_tree(REPO)
    assert json.loads(r[LOG][FIX02C[LOG] - 1])["task_id"] == "DOCS-STATE-SYNC-001-FIX02C"
    return r


def before_fix02c(rows):
    return {LOG: rows[LOG][:FIX02B[LOG]], EXE: rows[EXE][:FIX02B[EXE]]}


def edit(rows, where, change):
    """Apply `change` to the parsed entry at where[file] in both mirrors; return the new line."""
    new = None
    for p in (LOG, EXE):
        e = json.loads(rows[p][where[p] - 1])
        change(e)
        new = json.dumps(e, ensure_ascii=False).encode()
        rows[p][where[p] - 1] = new
    return new


def ref_to(e, path, row):
    return next(r for r in e["verification"] if vlc.is_ref(r) and (r["file"], r["row"]) == (path, row))


def claim(rows, path, row):
    line = rows[path][row - 1]
    t = json.loads(line)
    return {"role": vlc.SUPERSEDES, "file": path, "row": row, "task_id": t["task_id"],
            "timestamp": t["timestamp"], "sha256": vlc.sha(line), "hash_method": vlc.METHOD}


def claims(rows, where):
    """Mirror-consistent forged claims: one per log copy of the target entry."""
    return [claim(rows, LOG, where[LOG]), claim(rows, EXE, where[EXE])]


def kinds(findings):
    return sorted((f["host"][0] if f["host"] else None, f["field"], f["problem"].split(":")[0]) for f in findings)


# -- positive regression -----------------------------------------------------------------------


def test_legal_fix02c_chain_passes_and_clears_only_the_two_timestamps(rows) -> None:
    r = vlc.verify(rows)
    assert r["blocking"] == []
    corrected = [f for f in r["findings"] if f["status"].startswith("CORRECTED")]
    assert len(corrected) == len(r["findings"]) == 4  # 2 refs x 2 mirrored FIX02B rows
    assert {(f["host"], f["field"], f["target"]) for f in corrected} == {
        (h, "timestamp", t) for h in ((LOG, 190), (EXE, 153)) for t in ((LOG, 189), (EXE, 152))}
    assert len(r["valid_supersessions"]) == 4


def test_unfixed_timestamp_gap_before_fix02c_fails(rows) -> None:
    r = vlc.verify(before_fix02c(rows))
    assert len(r["blocking"]) == 4 and all(f["field"] == "timestamp" and f["problem"] == "missing" for f in r["blocking"])


# -- the three cases the archived fix02c.py wrongly accepted ---------------------------------------


def test_fake_self_supersession_with_wrong_sha_fails(rows) -> None:
    rs = before_fix02c(rows)
    self_claims = claims(rs, FIX02B)

    def forge(e):
        ref_to(e, LOG, 186)["sha256"] = "0" * 64
        e["verification"].extend(copy.deepcopy(self_claims))

    forged = edit(rs, FIX02B, forge)
    decls = {vlc.sha(forged): {"target": ("DOCS-STATE-SYNC-001-FIX02B", "2026-10-13T23:24:33+08:00"),
                               "corrects": {(LOG, 186, "sha256")}}}  # even a matching declaration must not help
    r = vlc.verify(rs, decls)
    assert r["valid_supersessions"] == []
    blocking = kinds(r["blocking"])
    assert (LOG, "sha256", "does not match the row bytes") in blocking
    assert any(f["field"] == "role" and "self-reference" in f["problem"] for f in r["blocking"])


def test_fake_supersession_cycle_fails(rows) -> None:
    rs = before_fix02c(rows)
    to_b, to_fix = claims(rs, FIX02B), claims(rs, FIX)
    a = edit(rs, FIX, lambda e: e.setdefault("verification", []).extend(copy.deepcopy(to_b)))
    b = edit(rs, FIX02B, lambda e: e["verification"].extend(copy.deepcopy(to_fix)))
    decls = {vlc.sha(a): {"target": ("DOCS-STATE-SYNC-001-FIX02B", "2026-10-13T23:24:33+08:00"), "corrects": set()},
             vlc.sha(b): {"target": ("DOCS-STATE-SYNC-001-FIX", "2026-10-13T22:35:45+08:00"),
                          "corrects": {(LOG, 189, "timestamp"), (EXE, 152, "timestamp")}}}
    r = vlc.verify(rs, decls)
    assert r["valid_supersessions"] == []
    assert any("supersession cycle" in f["problem"] for f in r["blocking"])
    assert sum(f["field"] == "timestamp" for f in r["blocking"]) == 4  # nothing was exempted


def test_new_unfixed_sha_error_in_superseded_entry_stays_blocking(rows) -> None:
    rs = {p: list(v) for p, v in rows.items()}
    new_b = edit(rs, FIX02B, lambda e: ref_to(e, LOG, 187).__setitem__("sha256", "f" * 64))
    # keep FIX02C's claims exact for the edited FIX02B, so only the declaration scope decides
    new_c = edit(rs, FIX02C, lambda e: [r.__setitem__("sha256", vlc.sha(new_b)) for r in e["verification"]
                                        if r.get("role") == vlc.SUPERSEDES])
    decls = {vlc.sha(new_c): copy.deepcopy(next(iter(vlc.DECLARATIONS.values())))}
    r = vlc.verify(rs, decls)
    assert len(r["valid_supersessions"]) == 4
    assert {(f["host"], f["field"], f["target"]) for f in r["blocking"]} == {
        ((LOG, 190), "sha256", (LOG, 187)), ((EXE, 153), "sha256", (LOG, 187))}
    assert sum(f["status"].startswith("CORRECTED") for f in r["findings"]) == 4


# -- binding and per-field strictness -------------------------------------------------------------


def test_declaration_is_bound_to_the_exact_claiming_row(rows) -> None:
    rs = {p: list(v) for p, v in rows.items()}
    edit(rs, FIX02C, lambda e: e.__setitem__("objective", e["objective"] + " "))
    r = vlc.verify(rs)
    assert r["valid_supersessions"] == []
    assert sum(f["field"] == "timestamp" for f in r["blocking"]) == 4


@pytest.mark.parametrize("mutation", [*(f"drop {k}" for k in vlc.REQUIRED), "empty timestamp", "wrong sha256",
                                      "wrong timestamp", "wrong task_id", "wrong hash_method", "forward row",
                                      "missing row"])
def test_each_single_field_defect_is_detected(rows, mutation) -> None:
    host = (LOG, FIX02C[LOG])
    good = ref_to(json.loads(rows[LOG][host[1] - 1]), LOG, 186)
    assert vlc.ref_findings(good, rows, host) == []
    bad = copy.deepcopy(good)
    action, key = mutation.split(" ", 1)
    if action == "drop":
        bad.pop(key)
    elif mutation == "empty timestamp":
        bad["timestamp"] = ""
    elif mutation == "forward row":
        bad["row"] = host[1]
    elif mutation == "missing row":
        bad["row"] = 10 ** 6
    else:
        bad[key] = {"sha256": "0" * 64, "timestamp": "2026-10-13T20:49:42+08:00", "task_id": "X",
                    "hash_method": "sha256"}[key]
    assert vlc.ref_findings(bad, rows, host)
