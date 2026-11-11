"""SAI-304 (ADR-112): the claim store, the topic registry and the reads over Personal Context.

Everything runs in tmp_path with no model call. The fake library below only answers _current(source_id).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from sai.jsonl_store import append_jsonl_line
from sai.knowledge import claims as claims_mod
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef, claim_keys
from sai.knowledge.topics import TopicRegistry
from sai.runtime import support

WS = "workspace.local-default"
OK = {"label": "SUPPORTED", "basis": "quote_in_shown_passage"}
BAD = {"label": "FAILED", "basis": "quote_in_shown_passage"}


class FakeLibrary:
    def __init__(self, tmp: Path, shelves: dict[str, tuple[str, str]]) -> None:
        self.file = tmp / "library" / "shelves.jsonl"
        self.workspace_id = WS
        self.shelves = shelves

    def _current(self, source_id):
        shelf = self.shelves.get(source_id)
        return {"domain": shelf[0], "topic": shelf[1]} if shelf else None


def _store(tmp: Path, shelves: dict[str, tuple[str, str]] | None = None) -> ClaimStore:
    library = FakeLibrary(tmp, shelves or {"s1": ("企業管理", "AI 導入"), "s2": ("人工智慧", "AI 導入"), "s3": ("未分類", "")})
    return ClaimStore.for_library(library)


def _ref(source: str, quote: str, key: str | None = None, *, context: str | None = None,
         origin: str = "essence") -> EvidenceRef:
    return EvidenceRef(source_id=source, quote=quote, independence_key=key or source, context=context, origin=origin)


def _lines(store: ClaimStore) -> list[str]:
    return store.file.read_text(encoding="utf-8").splitlines() if store.file.exists() else []


# -- topics and links ------------------------------------------------------------------------------------------


def test_a_claim_links_only_the_topics_its_evidence_came_from(tmp_path):
    store = _store(tmp_path)
    one = store.propose("導入後成本降低", [_ref("s1", "成本降低")], [OK])
    assert len(one.topic_ids) == 1
    both = store.propose("導入後成本降低", [_ref("s2", "成本降低")], [OK])
    assert both.id == one.id and len(both.topic_ids) == 2
    assert len(store.list(scope="library")) == 1
    assert store.topics.rows()[one.topic_ids[0]].domain == "企業管理"


def test_a_source_without_a_topic_links_nothing_and_the_claim_still_exists(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("沒有主題的句子", [_ref("s3", "沒有主題")], [OK])
    assert claim.topic_ids == [] and store.get(claim.id)[0].id == claim.id
    assert store.list(topic_id="tpc_nothing") == []


def test_a_new_topic_name_and_a_domain_carry_keep_the_claim_evidence_and_topic_id(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("句子", [_ref("s1", "引文一")], [OK])
    topic_id = claim.topic_ids[0]
    evidence_id = claim.support[0].id
    ref = claim.support[0].ref
    store.library.shelves["s1"] = ("企業管理", "新主題")
    renamed = store.get(claim.id)[0]
    assert renamed.id == claim.id
    assert renamed.topic_ids == [topic_id]
    assert renamed.support[0].id == evidence_id
    assert renamed.support[0].ref == ref
    assert store.topics.resolve("企業管理", "AI 導入", create=False) == topic_id
    assert store.topics.resolve("企業管理", "新主題", create=False) is None
    assert store.topics.carry("企業管理", "AI 導入", "新領域") == topic_id
    carried = store.get(claim.id)[0]
    assert carried.id == claim.id
    assert carried.topic_ids == [topic_id]
    assert carried.support[0].id == evidence_id
    assert carried.support[0].ref == ref
    assert store.topics.resolve("新領域", "AI 導入", create=False) == topic_id
    assert store.topics.rows()[topic_id].id == topic_id


def test_reshelving_keeps_the_old_link_and_a_new_extraction_adds_one(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("句子", [_ref("s1", "引文一")], [OK])
    store.library.shelves["s1"] = ("人工智慧", "AI 導入")
    assert store.get(claim.id)[0].topic_ids == claim.topic_ids
    again = store.propose("句子", [_ref("s1", "引文二")], [OK])
    assert len(again.topic_ids) == 2 and again.topic_ids[0] == claim.topic_ids[0]


def test_a_topic_emptied_and_refilled_keeps_its_id_and_a_reload_reads_the_same_ids(tmp_path):
    registry = TopicRegistry(tmp_path / "topics.jsonl", WS)
    first = registry.resolve("醫學", "護理", create=True)
    assert registry.resolve("醫學", "護理", create=True) == first
    assert TopicRegistry(tmp_path / "topics.jsonl", WS).resolve("醫學", "護理", create=False) == first
    assert registry.resolve("醫學", "沒有", create=False) is None
    assert len(registry.rows()) == 1  # a lookup never mints


def test_two_threads_resolving_one_new_topic_get_one_id(tmp_path):
    registry = TopicRegistry(tmp_path / "topics.jsonl", WS)
    got: list[str] = []
    gate = threading.Barrier(4)

    def run():
        gate.wait()
        got.append(registry.resolve("醫學", "護理", create=True))

    threads = [threading.Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(got)) == 1 and len(registry.rows()) == 1


def test_carry_moves_one_topic_id_to_the_new_domain_and_leaves_the_rest(tmp_path):
    registry = TopicRegistry(tmp_path / "topics.jsonl", WS)
    moved = registry.resolve("舊", "T", create=True)
    other = registry.resolve("舊", "U", create=True)
    assert registry.carry("舊", "T", "新") == moved
    assert registry.resolve("新", "T", create=False) == moved
    assert registry.resolve("舊", "T", create=False) == moved  # half-way: both places share the id
    assert registry.resolve("舊", "U", create=False) == other
    assert registry.carry("舊", "T", "新") is None  # already there: nothing written
    assert registry.carry("舊", "V", "新") is None  # no id to carry
    taken = registry.resolve("別處", "T", create=True)
    assert registry.carry("舊", "T", "別處") is None and registry.resolve("別處", "T", create=False) == taken
    assert len(registry.file.read_text(encoding="utf-8").splitlines()) == 4


# -- states ----------------------------------------------------------------------------------------------------


def _candidate(store: ClaimStore, text: str = "成本降低 30%") -> claims_mod.Claim:
    return store.propose(text, [_ref("s1", text)], [OK])


def test_every_allowed_transition(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    assert (c.status, c.version) == ("confirmed", 2)
    same = store.act(c.id, "confirm", c.version)
    assert same.version == 2 and len(_lines(store)) == 2  # confirmed and not disputed: nothing written
    c = store.act(c.id, "retire", c.version)
    assert c.status == "retired"
    c = store.act(c.id, "restore", c.version)
    assert c.status == "confirmed"
    c = store.act(c.id, "reject", c.version)
    assert c.status == "rejected"
    c = store.act(c.id, "correct", c.version, text="成本降低 25%")
    assert (c.status, c.text) == ("confirmed", "成本降低 25%")
    c = store.act(c.id, "archive", c.version)
    assert c.status == "archived"
    c = store.act(c.id, "restore", c.version)
    assert c.status == "confirmed"
    versions = store.get(c.id)[1]
    assert [v.event for v in versions] == ["proposed", "confirmed", "retired", "restored", "rejected", "corrected",
                                           "archived", "restored"]


@pytest.mark.parametrize("setup, action", [
    ([], "retire"), ([], "restore"), (["confirm", "retire"], "reject"), (["confirm", "retire"], "retire"),
    (["reject"], "reject"), (["reject"], "confirm"), (["archive"], "confirm"), (["archive"], "reject"),
    (["archive"], "archive"), ([], "nonsense"),
])
def test_a_disallowed_transition_is_refused_and_writes_nothing(tmp_path, setup, action):
    store = _store(tmp_path)
    c = _candidate(store)
    for step in setup:
        c = store.act(c.id, step, c.version)
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(c.id, action, c.version)
    assert exc.value.code == ("bad_action" if action == "nonsense" else "bad_transition")
    assert exc.value.status == (400 if action == "nonsense" else 409)
    assert _lines(store) == before


@pytest.mark.parametrize("path, prior", [([], "candidate"), (["confirm"], "confirmed"), (["reject"], "rejected"),
                                         (["confirm", "retire"], "retired")])
def test_restore_returns_to_the_status_before_archive(tmp_path, path, prior):
    store = _store(tmp_path)
    c = _candidate(store)
    for step in path:
        c = store.act(c.id, step, c.version)
    c = store.act(c.id, "archive", c.version)
    assert c.status == "archived" and store.get(c.id)[1][-1].prior_status == prior
    assert store.act(c.id, "restore", c.version).status == prior


def test_a_rejected_wording_blocks_later_proposals_and_a_correction_moves_on(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store, "會降低成本")
    c = store.act(c.id, "reject", c.version)
    c = store.act(c.id, "correct", c.version, text="在流程標準化之後會降低成本")
    assert c.status == "confirmed"
    before = _lines(store)
    assert store.propose("會降低成本", [_ref("s2", "會降低成本")], [OK]) is None
    assert _lines(store) == before
    joined = store.propose("在流程標準化之後會降低成本", [_ref("s2", "會降低成本")], [OK])
    assert joined.id == c.id and len(joined.support) == 2


def test_correcting_a_rejected_claim_with_the_same_text_brings_it_back_and_evidence_joins_it(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store, "會降低成本")
    c = store.act(c.id, "reject", c.version)
    c = store.act(c.id, "correct", c.version, text="會降低成本")
    assert c.status == "confirmed" and c.quote_only_count == 1  # the old evidence still counts: same wording
    again = store.propose("會降低成本", [_ref("s2", "會降低成本")], [OK])
    assert again is not None and again.id == c.id and again.quote_only_count == 2


def test_a_proposal_equivalent_to_a_retired_claim_only_adds_evidence(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    c = store.act(c.id, "retire", c.version)
    again = store.propose("成本降低 30%", [_ref("s2", "成本降低 30%")], [OK])
    assert again.id == c.id and again.status == "retired" and len(again.support) == 2


def test_a_stale_version_is_refused_and_a_resend_of_the_same_action_writes_nothing(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    store.act(c.id, "confirm", 1)
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(c.id, "reject", 1)
    assert exc.value.code == "stale_version" and _lines(store) == before
    assert store.act(c.id, "confirm", 1).version == 2 and _lines(store) == before  # same op id: replayed


def test_correct_cannot_create_a_twin_of_another_live_claim(tmp_path):
    store = _store(tmp_path)
    a = _candidate(store, "成本降低 30%")
    b = _candidate(store, "成本降低 20%")
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(b.id, "correct", b.version, text="成本降低 ３０％")
    assert exc.value.code == "duplicate_of" and exc.value.extra["duplicate_of"] == a.id and _lines(store) == before


# -- evidence, labels and counts -----------------------------------------------------------------------------------


def test_quote_only_until_a_model_says_entailed(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    assert (c.support_count, c.quote_only_count, c.mismatch_count) == (0, 1, 0)
    c = store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert (c.support_count, c.quote_only_count) == (1, 0)


def test_a_firm_local_contradiction_beats_a_model_entailed_and_counts_as_counter(tmp_path):
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%")], [OK])  # the quote flips the direction
    assert c.support[0].support_label == "CONTRADICTED" and c.counter_count == 1 and c.support_count == 0
    c = store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert c.support[0].support_label == "CONTRADICTED" and c.support_count == 0 and c.counter_count == 1


def test_a_firm_neutral_is_a_mismatch_and_an_uncertain_one_is_quote_only(tmp_path):
    store = _store(tmp_path)
    firm = store.propose("喝水會降低成本", [_ref("s1", "如果流程標準化，會降低成本")], [OK])
    assert firm.support[0].set_by == "condition" and (firm.mismatch_count, firm.quote_only_count) == (1, 0)
    modelled = store.set_support(firm.support[0].id, "NEUTRAL", "prov/model", support.SUPPORT_VERSION)
    assert modelled.mismatch_count == 1
    unsure = store.propose("價格較不穩定", [_ref("s2", "價格穩定，供應不穩定")], [OK])
    label = unsure.support[0]
    assert label.support_label in ("UNCHECKED", "NEUTRAL") and unsure.mismatch_count == 0 and unsure.quote_only_count == 1


def test_model_labels_can_go_back_and_forth_and_every_write_lands(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    ev = c.support[0].id
    for label in ("ENTAILED", "CONTRADICTED", "ENTAILED"):
        c = store.set_support(ev, label, "prov/model", support.SUPPORT_VERSION)
    assert c.support[0].support_label == "ENTAILED" and len(_lines(store)) == 4
    same = store.set_support(ev, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert len(_lines(store)) == 4 and same.support_count == 1


def test_an_older_support_version_is_rechecked_on_read_without_rewriting_the_file(tmp_path, monkeypatch):
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%", context="導入後成本增加 30%。")], [OK])
    before = store.file.read_text(encoding="utf-8")
    monkeypatch.setattr(support, "SUPPORT_VERSION", "support/999")
    again = store.get(c.id)[0]
    assert again.support[0].support_label == "CONTRADICTED" and again.support[0].support_version == "support/4"
    assert store.file.read_text(encoding="utf-8") == before


def test_a_counter_quote_with_other_figures_counts_as_a_counter(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.add_evidence(c.id, "counter", _ref("s2", "成本增加 10%", origin="contradiction"), OK)
    assert c.counter_count == 1 and c.counter[0].support_label == "CONTRADICTED"


def test_evidence_from_one_document_counts_once_and_failed_quotes_count_nowhere(tmp_path):
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本降低 30%", "doc"), _ref("s2", "成本降低 30%。", "doc")], [OK, OK])
    assert c.quote_only_count == 1 and len(c.support) == 2
    c = store.add_evidence(c.id, "support", _ref("s3", "成本降低 30%", "other"), BAD)
    assert c.quote_only_count == 1 and c.support[-1].counted is None


def test_a_material_correction_resets_the_counts_and_keeps_the_old_evidence(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    c = store.add_evidence(c.id, "counter", _ref("s2", "成本增加 10%", origin="contradiction"), OK)
    assert (c.support_count, c.counter_count) == (1, 1)
    c = store.act(c.id, "correct", c.version, text="成本降低 20%")
    assert (c.support_count, c.quote_only_count, c.mismatch_count, c.counter_count) == (0, 0, 0, 0)
    assert len(c.support) == 1 and len(c.counter) == 1 and not c.support[0].current
    again = store.propose("成本降低 20%", [_ref("s1", "成本降低 30%")], [OK])  # same quote, new wording: new evidence
    assert again.id == c.id and len(again.support) == 2 and again.support[-1].current


def test_disputed_is_derived_from_op_order_and_survives_archive(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    c = store.add_evidence(c.id, "counter", _ref("s2", "成本增加 10%", origin="contradiction"), OK)
    assert c.review == "disputed" and c.status == "confirmed"
    c = store.act(c.id, "confirm", c.version)
    assert c.review == "none" and store.get(c.id)[1][-1].event == "reviewed"
    c = store.set_support(c.counter[0].id, "CONTRADICTED", "prov/model", support.SUPPORT_VERSION)
    assert c.review == "none"  # the same counter, checked again
    c = store.add_evidence(c.id, "counter", _ref("s3", "成本沒有降低", "other", origin="contradiction"), OK)
    assert c.review == "disputed"
    c = store.act(c.id, "archive", c.version)
    c = store.act(c.id, "restore", c.version)
    assert c.review == "disputed"
    assert [x.id for x in store.list(scope="library", review="disputed")] == [c.id]


# -- equivalence ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("a, b", [
    ("10²", "102"), ("5%", "5"), ("12 小時", "12 天"), ("會降低成本", "不會降低成本"),
    ("會降低成本", "如果流程標準化，會降低成本"), ("2024 年增加", "2025 年增加"), ("目前成本高", "過去成本高"),
    ("可能降低", "降低"), ("1,000 人", "1000 人"),
])
def test_wordings_that_are_different_claims(a, b):
    assert claim_keys(a)[:1] + claim_keys(a)[2:] != claim_keys(b)[:1] + claim_keys(b)[2:]


@pytest.mark.parametrize("a, b", [("成本降低 30%。", "成本降低 30%"), ("３０％", "30%"), ("３．５％", "3.5%"), ("成本，降低", "成本 降低")])
def test_wordings_that_are_one_claim(a, b):
    assert (claim_keys(a)[0], claim_keys(a)[2]) == (claim_keys(b)[0], claim_keys(b)[2])


def test_a_guard_that_raises_keys_the_claim_by_its_exact_text(tmp_path, monkeypatch):
    class Broken:
        def finditer(self, text):
            raise ValueError("boom")

    monkeypatch.setattr(support, "_TIME_WORDS", Broken())  # only the guard reads it; local checks still run
    text_key, guard, key = claim_keys("成本降低 30%")
    assert guard.ok is False and key.startswith("raw:")
    assert claim_keys("成本降低 30%")[2] == key
    assert claim_keys("成本降低 31%")[2] != key
    store = _store(tmp_path)
    c = _candidate(store)
    assert _candidate(store).id == c.id and len(_lines(store)) == 1
    store.act(c.id, "reject", 1)
    assert store.propose("成本降低 30%", [_ref("s2", "x")], [OK]) is None


# -- write integrity ------------------------------------------------------------------------------------------------


def test_a_torn_last_line_is_skipped_and_the_next_write_is_clean(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    with store.file.open("ab") as f:
        f.write(b'{"format": 1, "op_id": "half')
    assert store.integrity()["skipped_lines"] == 1 and [x.id for x in store.list(scope="library")] == [c.id]
    store.act(c.id, "confirm", 1)
    assert store.integrity() == {"skipped_lines": 1, "duplicate_ops": 0, "invalid_ops": 0}
    assert store.get(c.id)[0].status == "confirmed" and len(_lines(store)) == 3


def test_a_write_that_landed_but_raised_is_not_written_twice(tmp_path, monkeypatch):
    store = _store(tmp_path)
    c = _candidate(store)
    real = claims_mod.append_jsonl_line

    def landed_then_raised(path, line):
        real(path, line)
        raise OSError("disk said no after the write")

    monkeypatch.setattr(claims_mod, "append_jsonl_line", landed_then_raised)
    with pytest.raises(OSError):
        store.act(c.id, "confirm", 1)
    monkeypatch.setattr(claims_mod, "append_jsonl_line", real)
    again = store.act(c.id, "confirm", 1)
    assert again.version == 2 and len(_lines(store)) == 2
    nxt = store.act(c.id, "reject", 2)  # the next version is read from the file, not from a cache
    assert nxt.version == 3 and store.verify()["ok"]
    monkeypatch.setattr(claims_mod, "append_jsonl_line", landed_then_raised)
    with pytest.raises(OSError):
        store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    monkeypatch.setattr(claims_mod, "append_jsonl_line", real)
    store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert sum(1 for line in _lines(store) if '"set_support"' in line) == 1


def test_a_duplicated_op_counts_once_and_an_invalid_op_is_dropped_whole(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    line = _lines(store)[0]
    append_jsonl_line(store.file, line)
    assert store.integrity()["duplicate_ops"] == 1 and len(store.get(c.id)[1]) == 1
    bad = json.loads(line)
    bad["op_id"] = "op_bad"
    bad["claims"] = []
    bad["claim_evidence"][0]["claim_id"] = "clm_nope"
    append_jsonl_line(store.file, json.dumps(bad, ensure_ascii=False))
    report = store.verify()
    assert report["integrity"]["invalid_ops"] == 1 and report["invalid"][0]["op_id"] == "op_bad"
    assert len(store.get(c.id)[0].support) == 1


def test_registry_failure_writes_no_op_and_op_failure_leaves_a_harmless_topic(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(TopicRegistry, "_append", lambda self, row: (_ for _ in ()).throw(OSError("registry")))
    with pytest.raises(OSError):
        _candidate(store)
    assert not store.file.exists()
    monkeypatch.undo()
    monkeypatch.setattr(claims_mod, "append_jsonl_line", lambda path, line: (_ for _ in ()).throw(OSError("ops")))
    with pytest.raises(OSError):
        _candidate(store)
    assert len(store.topics.rows()) == 1 and store.verify()["ok"] and not store.file.exists()


def test_claims_check_reports_each_file_state(tmp_path, monkeypatch, capsys):
    import scripts.claims_check as check

    store = _store(tmp_path)
    c = _candidate(store)
    append_jsonl_line(store.file, _lines(store)[0])
    with store.file.open("ab") as f:
        f.write(b"{torn")
    monkeypatch.setattr(check, "Library", lambda ws, root: store.library)
    assert check.main(["--knowledge-root", str(tmp_path)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["integrity"] == {"skipped_lines": 1, "duplicate_ops": 1, "invalid_ops": 0}
    assert report["claims"] == 1 and report["uncarried_renames"] == [] and c.id


# -- Personal Context read as claims -----------------------------------------------------------------------------


def _pc(tmp_path):
    from sai.runtime.personal_context import PersonalContextStore

    return PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx")


def test_personal_context_items_map_to_the_four_statuses(tmp_path):
    from sai.knowledge.claims import personal_context_claims

    store = _pc(tmp_path)
    cand = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    conf = store.create(category="GOAL", title="g2", content="想跑馬拉松", workspace_id=WS)
    rej = store.create(category="GOAL", title="g3", content="想搬家", origin="INFERRED", workspace_id=WS)
    store.reject(rej.id)
    gone = store.create(category="GOAL", title="g4", content="想換工作", workspace_id=WS)
    store.deactivate(gone.id)
    by_id = {c.id: c for c in personal_context_claims(store, WS, "goal")}
    assert {by_id[cand.id].status, by_id[conf.id].status, by_id[rej.id].status, by_id[gone.id].status} == {
        "candidate", "confirmed", "rejected", "archived"}
    assert all(c.version == 1 and c.support_count == 0 and c.quote_only_count == 0 for c in by_id.values())
    assert personal_context_claims(store, WS, "PROFILE") == []


def test_personal_context_corrections_keep_the_root_id_and_count_versions(tmp_path):
    from sai.knowledge.claims import personal_context_act, personal_context_claims, personal_context_get

    store = _pc(tmp_path)
    root = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    c = personal_context_act(store, WS, root.id, "correct", 1, "想學韓文")
    c = personal_context_act(store, WS, c.id, "correct", 2, "想學法文")
    assert c.id == root.id and c.version == 3 and c.text == "想學法文" and c.status == "confirmed"
    assert [i.title for i in store.list_all(workspace_id=WS) if i.status == "active"] == ["想學法文"]
    assert [x.id for x in personal_context_claims(store, WS)] == [root.id]  # superseded items are history
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, root.id, "confirm", 1)
    assert exc.value.code == "stale_version"
    for action in ("retire", "restore"):
        with pytest.raises(ClaimError) as exc:
            personal_context_act(store, WS, root.id, action, 3)
        assert exc.value.code == "not_supported_for_personal_context" and exc.value.status == 400
    assert personal_context_get(store, WS, root.id).version == 3


def test_a_rejected_personal_context_item_can_be_corrected_once_and_not_archived(tmp_path):
    from sai.knowledge.claims import personal_context_act, personal_context_get

    store = _pc(tmp_path)
    root = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    assert personal_context_act(store, WS, root.id, "reject", 1).status == "rejected"
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, root.id, "archive", 1)
    assert exc.value.code == "not_supported_for_personal_context"
    results: list = []
    gate = threading.Barrier(2)

    def correct():
        gate.wait()
        try:
            results.append(personal_context_act(store, WS, root.id, "correct", 1, "想學韓文"))
        except ClaimError as err:
            results.append(err.code)

    threads = [threading.Thread(target=correct) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(type(r).__name__ for r in results) == ["Claim", "str"]
    heads = [i for i in store.list_all(workspace_id=WS) if i.supersedes == root.id]
    assert len(heads) == 1 and heads[0].lifecycle == "CONFIRMED" and heads[0].status == "active"
    claim = personal_context_get(store, WS, root.id)
    assert claim.status == "confirmed" and claim.version == 2
    assert store.get(root.id).lifecycle == "REJECTED"  # the old row is not rewritten


# -- fix round: counter quote check, set_support recheck, carry, links -------------------------------------------


def test_counter_quote_check_locates_the_quote_and_skips_the_figure_match(tmp_path):
    from sai.knowledge.claims import counter_quote_check

    source = "導入一年後，成本增加 10%。部分廠商宣稱成本增加 50%。"
    passed = counter_quote_check(source, "成本增加 10%", source_id="s2")
    assert passed["label"] == "SUPPORTED" and passed["checks"][0]["ok"] and passed["checks"][0]["source_id"] == "s2"
    assert set(passed) == {"label", "basis", "checks"}
    framed = counter_quote_check(source, "成本增加 50%")
    assert framed["label"] == "FAILED" and "framed" in framed["checks"][0]["reason"]
    missing = counter_quote_check(source, "成本增加 20%")
    assert missing["label"] == "FAILED" and missing["checks"][0]["reason"] == "the quote is not in the source"
    store = _store(tmp_path)
    c = store.add_evidence(_candidate(store).id, "counter", _ref("s2", "成本增加 10%", origin="contradiction"), passed)
    assert c.counter_count == 1
    c = store.add_evidence(c.id, "counter", _ref("s1", "成本增加 50%", origin="contradiction"), framed)
    assert c.counter_count == 1 and c.counter[-1].counted is None


def test_set_support_reruns_local_checks_from_an_older_support_version(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(support, "SUPPORT_VERSION", "support/0")
        patch.setattr(support, "local_checks", lambda *_a, **_k: [])  # the old version found nothing
        c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%", context="導入後成本增加 30%。")], [OK])
    ev = c.support[0].id
    c = store.set_support(ev, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    row = json.loads(_lines(store)[-1])["claim_support"][0]
    assert row["checks"] and row["support_version"] == support.SUPPORT_VERSION
    assert c.support[0].support_label == "CONTRADICTED" and c.support_count == 0


def test_carry_strips_names_like_resolve(tmp_path):
    registry = TopicRegistry(tmp_path / "topics.jsonl", WS)
    moved = registry.resolve("舊", "T", create=True)
    assert registry.carry(" 舊 ", "T ", " 新") == moved
    assert registry.rows()[moved].domain == "新" and registry.resolve("新", "T", create=False) == moved


def test_get_returns_the_links_and_integrity_of_the_same_read(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    claim, versions, links, integrity = store.get(c.id)
    assert claim.id == c.id and len(versions) == 1 and integrity == {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
    assert [(t.topic_id, t.basis, t.evidence_id) for t in links] == [(c.topic_ids[0], "evidence", c.support[0].id)]


# -- fix round: the §5 table for Personal Context ----------------------------------------------------------------


def _pc_item(store, status: str):
    item = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    if status == "confirmed":
        store.confirm(item.id)
    elif status == "rejected":
        store.reject(item.id)
    elif status == "archived":
        store.deactivate(item.id)
    return item


@pytest.mark.parametrize("status, action", [
    ("rejected", "confirm"), ("archived", "confirm"), ("archived", "correct"),
    ("rejected", "reject"), ("archived", "reject"), ("archived", "archive"),
])
def test_a_personal_context_action_outside_the_table_is_409_and_writes_nothing(tmp_path, status, action):
    from sai.knowledge.claims import personal_context_act, personal_context_get

    store = _pc(tmp_path)
    item = _pc_item(store, status)
    assert personal_context_get(store, WS, item.id).status == status
    before = [repr(i) for i in store.list_all(workspace_id=WS)]
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, item.id, action, 1, "想學韓文" if action == "correct" else None)
    assert (exc.value.code, exc.value.status, exc.value.extra["current"]) == ("bad_transition", 409, status)
    assert [repr(i) for i in store.list_all(workspace_id=WS)] == before


def test_an_inference_whose_confirmation_lapsed_lists_as_candidate_until_confirmed_again(tmp_path):
    from sai.knowledge.claims import personal_context_act, personal_context_claims

    store = _pc(tmp_path)
    item = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", lifecycle="CONFIRMED",
                        workspace_id=WS)
    assert store.get(item.id).needs_reconfirmation
    assert [c.status for c in personal_context_claims(store, WS)] == ["candidate"]
    assert personal_context_act(store, WS, item.id, "confirm", 1).status == "confirmed"
    assert not store.get(item.id).needs_reconfirmation
    assert [c.status for c in personal_context_claims(store, WS)] == ["confirmed"]


def test_confirming_a_confirmed_personal_context_item_writes_nothing(tmp_path, monkeypatch):
    from sai.knowledge.claims import personal_context_act

    store = _pc(tmp_path)
    item = _pc_item(store, "confirmed")
    monkeypatch.setattr(store, "confirm", lambda *_a, **_k: pytest.fail("confirm reached the store"))
    assert personal_context_act(store, WS, item.id, "confirm", 1).status == "confirmed"
