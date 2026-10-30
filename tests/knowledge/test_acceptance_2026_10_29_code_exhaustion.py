"""Independent acceptance 2026-10-29, LIBRARY-REORG-001: reproduction of a finding.

Domain codes are never freed, but the proposal limit counts only the domains
in the tree now. After the Owner has tried 8 domain names (and emptied them),
a proposal for a new domain passes the limit check, and the accept gives the
source no code, without any message. Expected (plan section 10): an accepted
source has a code, or the proposal is dropped as over_limit.
LIB-GROWTH-DOMAIN-CAP-001: a proposal past the limit is merged into a close shelf that has a code, or,
with no close shelf, is written as needs-a-shelf, which accept refuses with the no-code reason.
"""

from __future__ import annotations

from tests.knowledge.test_library_reorg import FILES, FakeRouter, _html, _ok, _reply, _setup
from sai.knowledge.library_reorg import LibraryReorg


def test_accept_after_domain_codes_ran_out_gives_a_code_or_is_over_limit(tmp_path):
    library, _service, ids, _view = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    for name in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛"):  # the Owner tries 8 names in a row
        library.reshelve(b, domain=name, topic="t")
    assert len(library.tree()["domains"]) <= 2  # only 辛 and 未分類 are in the tree now
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "醫學", "topic": "護理", "title": "高血壓護理筆記", "reason": "r"})))
    import pytest
    from sai.knowledge.library_reorg import ReorgError

    result = reorg.reorganize(consent=_ok(reorg))
    (proposal,) = result["proposals"]  # nothing shares a word with 辛: it needs a shelf, it is not dropped
    assert proposal["needs_shelf"] == "no_free_domain_code" and result["counts"]["over_limit"] == 0
    with pytest.raises(ReorgError) as err:
        reorg.accept(proposal["id"])
    assert err.value.code == "no_free_domain_code"  # never accepted without a code


def test_accept_is_refused_with_a_reason_when_codes_ran_out_after_the_proposal(tmp_path):
    import pytest
    from sai.knowledge.library_reorg import ReorgError

    library, _service, ids, _view = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "醫學", "topic": "護理", "title": "高血壓護理筆記", "reason": "r"})))
    proposal = reorg.reorganize(consent=_ok(reorg))["proposals"][0]
    for name in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛"):  # the codes run out after the proposal
        library.reshelve(b, domain=name, topic="t")
    with pytest.raises(ReorgError) as err:
        reorg.accept(proposal["id"])
    assert err.value.code == "no_free_domain_code"
    assert reorg.pending()[0]["id"] == proposal["id"]  # nothing moved, the Owner can still skip it
    assert reorg.accept_all()["no_code"] == {proposal["id"]: "no_free_domain_code"}


def test_owner_move_is_refused_with_a_reason_when_no_code_is_left_or_the_name_is_too_long(tmp_path):
    import pytest

    library, _service, ids, _view = _setup(tmp_path, FILES)
    b = ids["n2.html"]
    for name in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛"):
        library.reshelve(b, domain=name, topic="t")
    with pytest.raises(ValueError, match="no_free_domain_code"):
        library.reshelve(b, domain="壬", topic="t")
    assert library.reshelve(b, domain="甲", topic="t")  # an old domain keeps its code and still works
    with pytest.raises(ValueError, match="name_too_long"):
        library.reshelve(b, domain="甲", topic="長" * 21)


THREE = {**FILES, "drop/n3.html": _html("n3", "氣喘 吸入劑 護理")}


def _batch(tmp_path, spend, proposals):
    """Spend codes with source n2 (Owner moves), then one organize run that proposes for note and n3."""
    library, _service, ids, _view = _setup(tmp_path, THREE)
    a, b, c = ids["note.html"], ids["n2.html"], ids["n3.html"]
    for domain, topic in spend:
        library.reshelve(b, domain=domain, topic=topic)
    rows = [{"source_id": sid, "domain": d, "topic": t, "title": f"T{sid[-4:]}", "reason": "r"}
            for sid, (d, t) in zip((a, c), proposals)]
    reorg = LibraryReorg(library, router=FakeRouter(_reply(*rows)))
    return reorg, reorg.reorganize(consent=_ok(reorg))


def test_one_batch_cannot_propose_more_new_topics_than_free_codes(tmp_path):
    # Re-test 2026-10-29 (bc07d1a): with 1 free topic code, one run proposed 2 new topics and wrote both.
    # LIB-GROWTH-DOMAIN-CAP-001: the second shares no word with a topic, so it needs a shelf (not dropped).
    reorg, result = _batch(tmp_path, [("醫學", f"舊{n}") for n in range(8)], [("醫學", "護理"), ("醫學", "藥理")])
    assert len(result["proposals"]) == 2 and result["counts"]["over_limit"] == 0 and result["counts"]["needs_shelf"] == 1
    first, second = result["proposals"]
    assert reorg.accept(first["id"])["code"]
    assert second["needs_shelf"] == "no_free_topic_code"
    assert reorg.accept_all()["no_code"] == {second["id"]: "no_free_topic_code"}


def test_one_batch_cannot_propose_more_new_domains_than_free_codes(tmp_path):
    reorg, result = _batch(tmp_path, [(name, "t") for name in "甲乙丙丁戊己庚"], [("醫學", "護理"), ("心理學", "情緒")])
    assert len(result["proposals"]) == 2 and result["counts"]["over_limit"] == 0 and result["counts"]["needs_shelf"] == 1
    first, second = result["proposals"]
    assert reorg.accept(first["id"])["code"]
    assert second["needs_shelf"] == "no_free_domain_code"  # no ninth domain code and nothing close
    assert reorg.accept_all()["no_code"] == {second["id"]: "no_free_domain_code"}
