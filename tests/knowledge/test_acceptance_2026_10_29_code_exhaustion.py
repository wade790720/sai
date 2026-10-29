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
