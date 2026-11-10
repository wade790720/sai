"""TEST-DATA-CLEANUP-001: scripts/cleanup_test_data.py on synthetic SAI roots."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignal, DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.vocabulary import DEFAULT_WORKSPACE_ID as WS

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "cleanup_test_data.py"
_spec = importlib.util.spec_from_file_location("cleanup_test_data", SCRIPT)
ctd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ctd)


def _seed(root: Path) -> dict[str, str]:
    data = root / "data"
    pc = PersonalContextStore(persist_dir=data / "context")
    sig = DomainSignalStore(persist_dir=data / "world")
    dom = DomainCandidateStore(persist_dir=data / "world")
    place = DomainPlacementStore(persist_dir=data / "world")
    kc = KnowledgeCandidateStore(persist_dir=data / "cognition")
    owner = UniverseRef.for_workspace(WS)

    demo_dom = dom.form_or_reinforce(workspace_id=WS, label="個人理財（示範）", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="sandbox-seed:個人理財（示範）",
        reason="沙盒示範領域", explicit_user_named=True))
    demo_kc = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="複利（示範）",
                                           payload={"canonical_name": "複利（示範）"},
                                           provenance={"origin": "SANDBOX_DEMO_SEED"}, metadata={"demo": True}))
    demo_place = place.attach(workspace_id=WS, knowledge_ref=demo_kc.id, domain_ref=demo_dom.id, by="sandbox-seed")
    worded = pc.create(category="PROJECT", title="【示範】寫完個人網站", content="x", workspace_id=WS)
    smoke = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="smoke test concept",
                                         payload={"canonical_name": "smoke test concept"},
                                         provenance={"origin": "SOURCE_GROUNDED"}))
    old = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="Old pricing note",
                                       payload={"canonical_name": "Old pricing note"},
                                       provenance={"origin": "SOURCE_GROUNDED"}, created_at="2026-01-05T10:00:00+00:00"))
    real = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="Value-based pricing",
                                        payload={"canonical_name": "Value-based pricing"},
                                        provenance={"origin": "SOURCE_GROUNDED"}, created_at="2026-10-01T10:00:00+00:00"))
    old_sig = sig._append_and_index(DomainSignal(workspace_id=WS, label="Marketing", reason="turn",
                                                 created_at="2026-01-06T00:00:00+00:00",
                                                 updated_at="2026-01-06T00:00:00+00:00", source_run_ids=["run_a"]))
    real_pc = pc.create(category="GOAL", title="Ship the website", content="by November", workspace_id=WS)
    # an already archived item is not offered again
    gone = pc.create(category="GOAL", title="old goal", content="", workspace_id=WS)
    pc.deactivate(gone.id)
    return {"demo_dom": demo_dom.id, "demo_kc": demo_kc.id, "demo_place": demo_place.id, "worded": worded.id,
            "smoke": smoke.id, "old": old.id, "real": real.id, "old_sig": old_sig.id, "real_pc": real_pc.id,
            "gone": gone.id}


def _tree(root: Path) -> dict[str, tuple]:
    """Every file and folder under root: content hash, size and mtime (a touch changes mtime)."""
    out = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        key = p.relative_to(root).as_posix()
        out[key] = ("dir",) if p.is_dir() else (hashlib.sha256(p.read_bytes()).hexdigest(), st.st_size, st.st_mtime_ns)
    return out


def _data_files(root: Path) -> dict[str, str]:
    return {k: v[0] for k, v in _tree(root / "data").items() if not k.startswith("world_snapshots") and v != ("dir",)}


def _group_of(preview: dict, item_id: str) -> dict:
    return next(g for g in preview["groups"] if any(m["id"] == item_id for m in g["members"]))


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "sai_root"
    ids = _seed(r)
    return r, ids


def _preview(r: Path, out: Path, *extra: str) -> dict:
    assert ctd.main(["--preview", "--root", str(r), "--json-out", str(out), *extra]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_preview_groups_by_demo_wording_cutoff_and_source(root, tmp_path):
    r, ids = root
    p = _preview(r, tmp_path / "p.json", "--before", "2026-02-01")
    assert _group_of(p, ids["demo_kc"])["reason_code"] == "adr069_demo"
    assert _group_of(p, ids["demo_dom"])["reason_code"] == "adr069_demo"
    assert _group_of(p, ids["demo_place"])["reason_code"] == "adr069_demo"  # endpoints are demo
    assert _group_of(p, ids["worded"])["reason_code"] == "demo_or_test_wording"
    assert _group_of(p, ids["smoke"])["reason_code"] == "demo_or_test_wording"
    assert _group_of(p, ids["old"])["reason_code"] == "before_cutoff"
    assert _group_of(p, ids["old_sig"])["reason_code"] == "before_cutoff"
    g = _group_of(p, ids["real"])
    assert g["reason_code"] == "source_run" and g["key"] == "SOURCE_GROUNDED @ 2026-10-01"
    assert all(m["id"] != ids["gone"] for g in p["groups"] for m in g["members"])
    assert [g["group_id"] for g in p["groups"]] == [f"g{i}" for i in range(1, len(p["groups"]) + 1)]
    for g in p["groups"]:
        assert g["count"] == len(g["members"]) and 1 <= len(g["samples"]) <= 3 and g["reason"]
        assert set(g["samples"][0]) == {"store", "id", "title", "created_at", "source"}
    assert p["earliest_by_source"] == {}  # a cutoff was given


def test_preview_without_before_reports_earliest_dates_instead(root, tmp_path):
    r, ids = root
    p = _preview(r, tmp_path / "p.json")
    assert _group_of(p, ids["old"])["reason_code"] == "source_run"
    assert p["earliest_by_source"]["knowledge_candidates / SOURCE_GROUNDED"]["earliest_created_at"].startswith(
        "2026-01-05")


def test_preview_is_byte_for_byte_read_only(root, tmp_path):
    """A separate process, as the Owner runs it: no file or folder appears, changes or is touched."""
    r, _ = root
    before = _tree(r)
    env = {**os.environ, "SAI_ROOT": str(r), "PYTHONIOENCODING": "utf-8"}  # also the default resolution points at the synthetic root
    for args in (["--preview", "--root", str(r), "--json-out", str(tmp_path / "out.json")],
                 ["--preview", "--before", "2026-02-01"]):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env, cwd=str(tmp_path))
        assert proc.returncode == 0, proc.stderr
        assert "g1" in proc.stdout
    assert _tree(r) == before


def test_preview_refuses_json_out_inside_data_root(root):
    r, _ = root
    before = _tree(r)
    with pytest.raises(SystemExit, match="REFUSED"):
        ctd.main(["--preview", "--root", str(r), "--json-out", str(r / "data" / "p.json")])
    assert _tree(r) == before


def _apply(r, pj, groups, confirm="CLEANUP", *extra):
    return ctd.main(["--apply", "--root", str(r), "--from-preview", str(pj), "--groups", groups,
                     "--confirm", confirm, *extra])


def test_apply_snapshots_first_archives_named_groups_only_and_restore_is_byte_identical(root, tmp_path, monkeypatch,
                                                                                         capsys):
    r, ids = root
    pj = tmp_path / "p.json"
    p = _preview(r, pj, "--before", "2026-02-01")
    pristine = _data_files(r)
    pristine_bytes = {rel: (r / "data" / rel).read_bytes() for rel in pristine}
    named =[_group_of(p, ids["demo_kc"]), _group_of(p, ids["worded"]), _group_of(p, ids["old_sig"])]
    capsys.readouterr()

    from sai.runtime.world_reset import PersonalWorldResetService

    order = []
    real_snapshot = PersonalWorldResetService.snapshot

    def spy(self, **kw):
        order.append(("snapshot", _data_files(r) == pristine))
        return real_snapshot(self, **kw)

    monkeypatch.setattr(PersonalWorldResetService, "snapshot", spy)
    assert _apply(r, pj, ",".join(g["group_id"] for g in named)) == 0
    out = capsys.readouterr().out
    assert order == [("snapshot", True)]  # snapshot ran once, before anything changed

    result = json.loads(out[: out.index("\nsnapshot:")])
    assert all(result["groups"][g["group_id"]] == {"archived": g["count"]} for g in named)
    assert f"--restore {result['snapshot_id']}" in result["restore_command"]
    assert result["restore_command"] in out

    data = r / "data"
    assert KnowledgeCandidateStore(persist_dir=data / "cognition").get(ids["demo_kc"]).status == "REJECTED"
    pc = PersonalContextStore(persist_dir=data / "context")
    assert pc.get(ids["worded"]).status == "archived"
    assert pc.get(ids["worded"]).metadata["cleanup"]["ticket"] == "TEST-DATA-CLEANUP-001"
    assert DomainSignalStore(persist_dir=data / "world").get(ids["old_sig"]).metadata["cleanup"]["status"] == "archived"
    # untouched: groups that were not named
    assert pc.get(ids["real_pc"]).status == "active"
    kc = KnowledgeCandidateStore(persist_dir=data / "cognition")
    assert kc.get(ids["real"]).status == "CANDIDATE" and kc.get(ids["old"]).status == "CANDIDATE"
    assert DomainCandidateStore(persist_dir=data / "world").get(ids["demo_dom"]).lifecycle != "REJECTED"
    # append-only: every earlier line is still there, byte for byte
    for rel, old_bytes in pristine_bytes.items():
        new_bytes = (data / rel).read_bytes()
        assert new_bytes.startswith(old_bytes)
        if new_bytes != old_bytes:
            assert rel in {"cognition/candidates.jsonl", "context/items.jsonl", "world/domain_signals.jsonl"}

    snap = result["snapshot_id"]
    assert ctd.main(["--restore", snap, "--root", str(r)]) == 0
    assert _data_files(r) == pristine


def test_apply_refusals(root, tmp_path):
    r, ids = root
    pj = tmp_path / "p.json"
    p = _preview(r, pj)
    gid = _group_of(p, ids["demo_kc"])["group_id"]
    pristine = _tree(r)
    with pytest.raises(SystemExit, match="--confirm CLEANUP"):
        _apply(r, pj, gid, confirm="")
    with pytest.raises(SystemExit, match="unknown group"):
        _apply(r, pj, "g999")
    with pytest.raises(SystemExit, match="from-preview"):
        ctd.main(["--apply", "--root", str(r), "--groups", gid, "--confirm", "CLEANUP"])
    assert _tree(r) == pristine

    # stale preview: an item changes after the preview
    data = r / "data"
    pc = PersonalContextStore(persist_dir=data / "context")
    item = pc.get(ids["worded"])
    pc._append_and_index(replace(item, content="edited"))
    changed = _tree(r)
    with pytest.raises(SystemExit, match="changed since that preview"):
        _apply(r, pj, gid)
    assert _tree(r) == changed
    assert not (data / "world_snapshots").exists()


def test_apply_and_restore_refuse_the_real_root(root, tmp_path, monkeypatch):
    r, ids = root
    pj = tmp_path / "p.json"
    gid = _group_of(_preview(r, pj), ids["demo_kc"])["group_id"]
    monkeypatch.setenv("SAI_REAL_ROOT", str(r))  # make the synthetic root count as the person's data
    with pytest.raises(SystemExit, match="allow-real-root"):
        _apply(r, pj, gid)
    with pytest.raises(SystemExit, match="allow-real-root"):
        ctd.main(["--restore", "reset_x", "--root", str(r)])
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    with pytest.raises(SystemExit, match="SAI_REQUIRE_ISOLATED_ROOT"):
        _apply(r, pj, gid, "CLEANUP", "--allow-real-root")
    assert not (r / "data" / "world_snapshots").exists()
    monkeypatch.delenv("SAI_REQUIRE_ISOLATED_ROOT")
    assert _apply(r, pj, gid, "CLEANUP", "--allow-real-root") == 0  # explicit opt-in works


def test_runtime_restore_refuses_a_snapshot_with_files_it_cannot_restore(root, tmp_path):
    """The runtime's own reset service has no knowledge file: it must not half-restore a cleanup snapshot."""
    from sai.runtime.world_reset import WorldResetError

    r, _ = root
    service, _stores = ctd._service(r)
    manifest = service.snapshot(actor="t", action="pre_cleanup")
    assert "knowledge_candidates" in manifest.files_captured
    service.extra_files = {}
    with pytest.raises(WorldResetError, match="knowledge_candidates"):
        service.restore(snapshot_id=manifest.snapshot_id, actor="t")


def test_restore_accepts_a_runtime_snapshot_that_holds_the_note(root):
    """The runtime's reset service snapshots the person's note too; --restore must bring it back, not refuse."""
    from sai.runtime.about_you import AboutYouRepository
    from sai.runtime.world_reset import PersonalWorldResetService

    r, _ = root
    data = r / "data"
    note = AboutYouRepository(persist_dir=data / "context")
    note.save(WS, "# 我的", None)
    runtime = PersonalWorldResetService(
        workspace_id=WS, personal_context=PersonalContextStore(persist_dir=data / "context"),
        domain_signals=DomainSignalStore(persist_dir=data / "world"),
        domain_candidates=DomainCandidateStore(persist_dir=data / "world"),
        domain_placements=DomainPlacementStore(persist_dir=data / "world"),
        snapshot_dir=data / "world_snapshots", about_you=note)
    snap = runtime.snapshot(actor="t")
    assert "about_you" in snap.files_captured
    before = _data_files(r)
    note.save(WS, "# 之後", note.latest_version(WS).version_id)
    assert ctd.main(["--restore", snap.snapshot_id, "--root", str(r)]) == 0
    assert _data_files(r) == before
    assert AboutYouRepository(persist_dir=data / "context").latest_version(WS).markdown == "# 我的"


# -- review round (architect): runtime guard, signals, labels, ingest batches --------------


@pytest.fixture(autouse=True)
def _runtime_not_running(monkeypatch):
    """apply/restore read the OS listening table; tests must not depend on a runtime on this machine."""
    monkeypatch.setattr(ctd, "_runtime_listening", lambda port=8787: False)


def test_apply_and_restore_refuse_while_the_runtime_listens(root, tmp_path, monkeypatch):
    r, ids = root
    pj = tmp_path / "p.json"
    gid = _group_of(_preview(r, pj), ids["demo_kc"])["group_id"]
    before = _tree(r)
    monkeypatch.setattr(ctd, "_runtime_listening", lambda port=8787: True)
    with pytest.raises(SystemExit, match="Stop the runtime first"):
        _apply(r, pj, gid)
    with pytest.raises(SystemExit, match="Stop the runtime first"):
        ctd.main(["--restore", "reset_x", "--root", str(r)])
    assert _tree(r) == before


def test_listening_table_parser_reads_netstat_without_connecting():
    win = """
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1504
  TCP    127.0.0.1:52011        127.0.0.1:8787         ESTABLISHED     900
"""
    assert not ctd.listening_in(win, 8787)  # a client connected TO 8787 is not a listener
    assert ctd.listening_in(win + "  TCP    127.0.0.1:8787         0.0.0.0:0              LISTENING       4242\n", 8787)
    assert ctd.listening_in("  TCP    127.0.0.1:8787    0.0.0.0:0    接聽中    4242\n", 8787)  # localized state
    assert ctd.listening_in("  TCP    [::1]:8787             [::]:0                 LISTENING       7\n", 8787)
    assert ctd.listening_in("tcp        0      0 127.0.0.1:8787          0.0.0.0:*               LISTEN\n", 8787)
    assert not ctd.listening_in("  TCP    127.0.0.1:18787        0.0.0.0:0              LISTENING       7\n", 8787)


def test_preview_labels_wording_and_domain_groups(root, tmp_path):
    r, ids = root
    p = _preview(r, tmp_path / "p.json")
    wording = _group_of(p, ids["worded"])
    assert wording["default_selected"] is False and ctd.NOTE_WORDING in wording["notes"]
    domain = _group_of(p, ids["demo_dom"])
    assert ctd.NOTE_DOMAIN in domain["notes"] and domain["default_selected"] is True
    assert all(ctd.NOTE_DOMAIN not in g["notes"] for g in p["groups"] if "domain_candidates" not in g["store"])
    out = ctd.render_table(p)
    assert "注意：" + ctd.NOTE_WORDING in out and "注意：" + ctd.NOTE_DOMAIN in out


def test_ingest_batch_is_one_group_across_stores_and_applies(root, tmp_path, capsys):
    from sai.runtime.domain_placement import PlacementObservation

    r, ids = root
    data = r / "data"
    kc = KnowledgeCandidateStore(persist_dir=data / "cognition")
    owner = UniverseRef.for_workspace(WS)
    batch = "ingest-20260301T000000Z-abcd1234"
    a = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="Pricing power",
                                     payload={"canonical_name": "Pricing power"}, run_id=batch,
                                     provenance={"origin": "SOURCE_GROUNDED", "run_id": batch}))
    b = kc.append(KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="Moats",
                                     payload={"canonical_name": "Moats"}, run_id="ingest-other-1",
                                     provenance={"origin": "SOURCE_GROUNDED"}))
    dom = DomainCandidateStore(persist_dir=data / "world").form_or_reinforce(
        workspace_id=WS, label="Business", observation=DomainObservation(
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref="youtube:x"))
    place = DomainPlacementStore(persist_dir=data / "world").record_or_reinforce(
        workspace_id=WS, knowledge_ref=a.id, domain_ref=dom.id, observation=PlacementObservation(
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref=batch))

    pj = tmp_path / "p.json"
    p = _preview(r, pj)
    g = _group_of(p, a.id)
    assert g["reason_code"] == "ingest_batch" and g["key"] == batch
    assert {m["id"] for m in g["members"]} == {a.id, place.id}
    assert g["store"] == "domain_placements+knowledge_candidates" and g["default_selected"] is False
    assert _group_of(p, b.id)["key"] == "ingest-other-1"  # another batch, another group
    assert _group_of(p, dom.id)["reason_code"] == "source_run"  # not linkable by run id: stays per store

    capsys.readouterr()
    assert _apply(r, pj, g["group_id"]) == 0
    assert KnowledgeCandidateStore(persist_dir=data / "cognition").get(a.id).status == "REJECTED"
    assert DomainPlacementStore(persist_dir=data / "world").get(place.id).lifecycle == "REJECTED"
    assert KnowledgeCandidateStore(persist_dir=data / "cognition").get(b.id).status == "CANDIDATE"


def _formation(data):
    from sai.runtime.domain_formation import DomainFormationService

    pc = PersonalContextStore(persist_dir=data / "context")
    sig = DomainSignalStore(persist_dir=data / "world")
    dom = DomainCandidateStore(persist_dir=data / "world")
    return sig, DomainFormationService(workspace_id=WS, personal_context=pc, domain_signals=sig,
                                       domain_candidates=dom, enabled=True)


@pytest.mark.parametrize("archived", [False, True])
def test_an_archived_signal_no_longer_counts_toward_formation(tmp_path, archived):
    from sai.runtime.world_router import WorldRouterOutcome

    data = tmp_path / "root" / "data"
    sig, formation = _formation(data)
    old = sig.record(workspace_id=WS, label="Marketing", run_id="run_aaaaaaaaaaaa")
    sig.record(workspace_id=WS, label="Marketing", run_id="run_bbbbbbbbbbbb")
    if archived:
        assert ctd._archive("domain_signals", {"domain_signals": sig}, None, old.id, "g1 test") == "archived"
        assert sig.find_by_label(workspace_id=WS, label="Marketing") is None
    new = sig.record(workspace_id=WS, label="Marketing", run_id="run_cccccccccccc")
    result = formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "Marketing"}]))
    assert result.error is None
    if archived:
        # a fresh signal: only the new mention counts, so one run is not enough to form
        assert new.id != old.id and new.observed_count == 1 and result.formed == []
        reloaded = DomainSignalStore(persist_dir=data / "world")
        assert reloaded.find_by_label(workspace_id=WS, label="Marketing").id == new.id
    else:
        assert new.id == old.id and [c.label for c in result.formed] == ["Marketing"]


# -- --members: archive single items of a group -----------------------------------------------


def _row_hashes(r: Path) -> dict[str, str]:
    return {f"{store}/{last['id']}": ctd._row_hash(last)
            for store, rel in ctd.FILES.items() for _first, last in ctd._latest_rows(r / "data" / rel)}


def _signal_group(r: Path, tmp_path: Path):
    sig = DomainSignalStore(persist_dir=r / "data" / "world")
    made = [sig._append_and_index(DomainSignal(workspace_id=WS, label=f"Topic {n}", reason="turn",
                                               created_at="2026-03-01T00:00:00+00:00",
                                               updated_at="2026-03-01T00:00:00+00:00"))
            for n in range(4)]
    pj = tmp_path / "p.json"
    p = _preview(r, pj)
    g = _group_of(p, made[0].id)
    assert {m["id"] for m in g["members"]} == {s.id for s in made}  # one group of four
    return pj, g, [s.id for s in made]


def test_apply_members_archives_only_the_named_ids_and_restore_is_byte_identical(root, tmp_path, capsys):
    r, _ = root
    pj, g, sigs = _signal_group(r, tmp_path)
    pristine = _data_files(r)
    pristine_bytes = {rel: (r / "data" / rel).read_bytes() for rel in pristine}
    rows = _row_hashes(r)
    chosen = [sigs[1], sigs[3]]
    capsys.readouterr()
    assert _apply(r, pj, g["group_id"], "CLEANUP", "--members", ",".join(chosen)) == 0
    out = capsys.readouterr().out
    result = json.loads(out[: out.index("\nsnapshot:")])
    assert sorted(result["archived_ids"]) == sorted(chosen)
    assert result["groups"] == {g["group_id"]: {"archived": 2}}

    sig = DomainSignalStore(persist_dir=r / "data" / "world")
    assert all(sig.get(i).metadata["cleanup"]["status"] == "archived" for i in chosen)
    after = _row_hashes(r)
    assert {k for k in rows if rows[k] != after[k]} == {f"domain_signals/{i}" for i in chosen}
    for rel, old_bytes in pristine_bytes.items():
        new_bytes = (r / "data" / rel).read_bytes()
        assert new_bytes == old_bytes or (rel == "world/domain_signals.jsonl" and new_bytes.startswith(old_bytes))

    assert ctd.main(["--restore", result["snapshot_id"], "--root", str(r)]) == 0
    assert _data_files(r) == pristine


def test_apply_members_refusals_change_nothing(root, tmp_path):
    r, ids = root
    pj, g, sigs = _signal_group(r, tmp_path)
    pristine = _tree(r)
    gid = g["group_id"]
    with pytest.raises(SystemExit, match="not in groups"):
        _apply(r, pj, gid, "CLEANUP", "--members", f"{sigs[0]},{ids['real']}")  # real is in another group
    with pytest.raises(SystemExit, match="not in groups"):
        _apply(r, pj, gid, "CLEANUP", "--members", "dsig_000000000000")
    with pytest.raises(SystemExit, match="needs --groups"):
        _apply(r, pj, "", "CLEANUP", "--members", sigs[0])
    with pytest.raises(SystemExit, match="--members is empty"):
        _apply(r, pj, gid, "CLEANUP", "--members", "")
    with pytest.raises(SystemExit, match="duplicate"):
        _apply(r, pj, gid, "CLEANUP", "--members", f"{sigs[0]},{sigs[0]}")
    assert _tree(r) == pristine
    assert not (r / "data" / "world_snapshots").exists()
