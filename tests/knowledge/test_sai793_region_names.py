"""SAI-793 (ADR-158): a region name that came only from Personal files goes to no model until the person renames the
region. The screen keeps the name and says where it comes from."""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from sai.cognition.candidates import CandidateKind
from sai.knowledge.region_names import kept_regions
from sai.runtime.domain_formation import FormationResult
from tests.knowledge import test_handbook as books
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai721_whole_answers import SENDING, World, _letter, _organise, _routing, _weekly
from tests.knowledge.test_sai725_sai_uses_it import add, server
from tests.knowledge.test_sai725_taken_away import sent, take

__all__ = ["sent", "server"]

#: The name that Sai proposed from the file. No file, concept or note holds it.
HERON, MINE = "白鷺港", "小店經營"


class Named(World):
    """`World`, and a region that Sai named after `sid`. The other two files sit in it too."""

    def __init__(self, server: Any, patch: pytest.MonkeyPatch) -> None:
        super().__init__(server, patch)
        self.named = self.accept(self.sid)
        for sid in (self.sid, self.other, self.third):
            self.core.library.move_to_region(sid, self.named)
        self.region = self.named

    def accept(self, *sids: str) -> str:
        """The organise run proposes the name for these files, and the person accepts that."""
        reorg, library = self.core.library_reorg, self.core.library
        for sid in sids:
            for one in library.placements.list_all(workspace_id=library.workspace_id, limit=10**6):
                if one.knowledge_ref == sid:
                    library.placements.detach(one.id, by="owner", reason="test")
        rows = [{"id": sid, "title": "一份", "head": "", "region_id": None} for sid in sids]
        answer = [{"source_id": sid, "region_id": "", "new_region": HERON, "title": "一份"} for sid in sids]
        made = reorg._write(answer, rows, model="qwen-a")["proposals"]
        (region,) = {reorg.accept(one["id"])["region_id"] for one in made}
        return str(region)

    def personal(self) -> None:
        take(self.server, "personal", self.cid, self.sid)

    def group(self) -> dict[str, Any]:
        groups = self.get("/v1/library")["groups"]
        return next(one for one in groups if one["region_id"] == self.named)

    def rename(self, name: str) -> None:
        change = json.dumps({"display_name": name}).encode()
        as_json = {"Content-Type": "application/json"}
        status, body = http("PATCH", f"{self.base}/v1/world/domains/{self.named}", change, as_json)
        assert status == 200, body


@pytest.fixture
def named(server: Any, monkeypatch: pytest.MonkeyPatch) -> Named:
    return Named(server, monkeypatch)


def _region_page(named: Named) -> None:
    """A question typed on the region page."""
    named.model().grown = "好。"
    about = {"type": "region", "id": named.named, "label": HERON, "metadata": {"source_ids": [named.other]}}
    body = {"input": "這裡在講什麼？", "provider": "qwen", "selected_context": about}
    assert post(named.base, "/v1/chat", body)[0] == 200


def _overview(named: Named) -> None:
    post(named.base, "/v1/essence", {"region_id": named.named, "language": "zh-TW"})


def _handbook(named: Named) -> None:
    of = f"{named.base}/v1/library/handbook"
    shown = http("GET", f"{of}?region_id={named.named}")[1]["preview"]
    consent = {key: shown[key] for key in ("purpose", "provider", "egress_host", "chain", "scope", "calls")}
    books.wait(named.base, post(named.base, "/v1/library/handbook", {"region_id": named.named, "consent": consent}))


def _names(named: Named) -> None:
    """The call that plans the region names of an organise run."""
    _cid, _items = add(named.base, {"房租.txt": "成本表和小店定價都先看房租。\n"})
    reorg = named.core.library_reorg
    named.model().generate_request(reorg.naming_request(reorg.catalogue()))


def _shadow(named: Named) -> None:
    """Jev, the second opinion on where a concept belongs."""

    def asked(title: str, _summary: str, domains: list[Any], *_a: Any, **_k: Any) -> None:
        names = ", ".join(one.display_name or one.label for one in domains)
        named.model().generate_request(SimpleNamespace(system="", prompt=f"{title}: {names}"))

    named.core.domain_formation.reflex = SimpleNamespace(domain_placement=asked)
    named.core.domain_formation.enabled = True
    found = SimpleNamespace(kind=CandidateKind.CONCEPT, id="c", title="房租", payload={})
    named.core.domain_formation.shadow_place([found], FormationResult(), run_id="run_1")


#: Each request that holds the name of a region.
NAMING: dict[str, Callable[[Any], None]] = {
    "organise": _organise,
    "names of an organise run": _names,
    "overview": _overview,
    "handbook": _handbook,
    "question on the region page": _region_page,
    "routing": _routing,
    "second opinion": _shadow,
    "letter": _letter,
    "weekly summary": _weekly,
}


@pytest.mark.parametrize("sender", NAMING)
def test_a_region_name_goes_to_a_model_while_its_file_is_knowledge(named: Named, sent: list[str], sender: str) -> None:
    sent.clear()
    NAMING[sender](named)
    assert any(HERON in prompt for prompt in sent)


@pytest.mark.parametrize("sender", [*NAMING, *(one for one in SENDING if one not in NAMING)])
def test_no_request_holds_a_region_name_that_only_a_personal_file_gave(
    named: Named, sent: list[str], sender: str
) -> None:
    named.personal()
    sent.clear()
    (NAMING.get(sender) or SENDING[sender])(named)
    assert sent
    assert not [prompt for prompt in sent if HERON in prompt]


@pytest.mark.parametrize("sender", [one for one in NAMING if one not in ("letter", "weekly summary")])
def test_after_a_rename_each_request_holds_the_persons_name_only(named: Named, sent: list[str], sender: str) -> None:
    named.personal()
    named.rename(MINE)
    sent.clear()
    NAMING[sender](named)
    assert any(MINE in prompt for prompt in sent)
    assert not [prompt for prompt in sent if HERON in prompt]


def test_the_screen_keeps_the_name_and_says_where_it_comes_from(named: Named) -> None:
    assert (named.group()["name"], named.group()["name_from_personal"]) == (HERON, False)
    named.personal()
    assert (named.group()["name"], named.group()["name_from_personal"]) == (HERON, True)
    assert named.get("/v1/world/districts")["districts"][named.named]["name_from_personal"]
    named.rename(HERON)  # the same name, and now the person chose it
    assert not named.group()["name_from_personal"]


def test_the_name_goes_out_again_once_the_file_is_knowledge(named: Named) -> None:
    named.personal()
    named.call_it_knowledge()
    assert not named.group()["name_from_personal"]


def test_a_name_that_another_file_gave_too_stays(named: Named) -> None:
    named.core.library_reorg._append({"id": "prop_x", "source_id": named.third, "to": {"new_region": HERON}})
    named.personal()
    assert kept_regions(named.core.library) == set()


def test_a_name_with_no_record_of_its_files_is_not_sent_once_a_file_is_personal(named: Named) -> None:
    """A row of an earlier Sai: nothing says which file the name came from, so a Personal one may be it."""
    named.core.library_reorg.file.unlink()
    assert kept_regions(named.core.library) == set()
    named.personal()
    assert kept_regions(named.core.library) == {named.named}


def test_a_name_the_person_or_a_conversation_gave_stays(named: Named) -> None:
    talked = _region(named.core, "談過的事").id
    named.personal()
    assert kept_regions(named.core.library) == {named.named}
    assert talked in named.core.library.region_index().names


def test_a_label_the_person_gave_finds_its_region(named: Named) -> None:
    """The routing step reads the person's name, so an answer with that name is the region and no second one."""
    named.rename(MINE)
    assert _region(named.core, MINE).id == named.named
