"""Independent acceptance 2026-10-29, LIBRARY-REORG-001: reproduction of a finding.

Domain codes are never freed, but the proposal limit counts only the domains
in the tree now. After the Owner has tried 8 domain names (and emptied them),
a proposal for a new domain passes the limit check, and the accept gives the
source no code, without any message. Expected (plan section 10): an accepted
source has a code, or the proposal is dropped as over_limit.
"""

from __future__ import annotations

from tests.knowledge.test_library_reorg import FILES, FakeRouter, _ok, _reply, _setup
from sai.knowledge.library_reorg import LibraryReorg


def test_accept_after_domain_codes_ran_out_gives_a_code_or_is_over_limit(tmp_path):
    library, _service, ids, _view = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    for name in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛"):  # the Owner tries 8 names in a row
        library.reshelve(b, domain=name, topic="t")
    assert len(library.tree()["domains"]) <= 2  # only 辛 and 未分類 are in the tree now
    reorg = LibraryReorg(library, router=FakeRouter(_reply(
        {"source_id": a, "domain": "醫學", "topic": "護理", "title": "高血壓護理筆記", "reason": "r"})))
    result = reorg.reorganize(consent=_ok(reorg))
    if result["proposals"]:
        done = reorg.accept(result["proposals"][0]["id"])
        assert done["code"], "accepted, but the source got no code"
    else:
        assert result["counts"]["over_limit"] == 1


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
