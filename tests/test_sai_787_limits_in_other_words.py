"""SAI-787. A limit on the body in words that no list holds ("nuts make my throat swell") reaches the answer: the
retrieval service knows it by examples of such entries, and the person can have a model mark the older entries. Made-up
people. The shares on labelled entries are measured by scripts/body_limit_eval.py."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from sai.errors import PersistenceError
from sai.knowledge.claims import ClaimError
from sai.runtime import limit_marks, personal_context
from sai.runtime.body_examples import ENTRIES
from sai.runtime.personal_context import (
    BODY_LIMIT_RULE,
    MARKED_BY_PERSON,
    MARKED_BY_SAI,
    PersonalContextStore,
    body_limit_mark,
    items_to_rank,
    select_relevant_context,
)
from sai.runtime.world_router import ROUTING_SYSTEM_PROMPT
from tests.knowledge.test_claim_store_library import _get, _post, _serve
from tests.knowledge.test_library_reorg import FakeRouter as Fake
from tests.test_sai_660_page_subject import _core
from tests.test_sai_735_context_by_meaning import DINNER, WORKSPACE, Service, _retriever

pytestmark = pytest.mark.quick

NUTS, BUDGET, MUM = "吃到堅果喉嚨會腫起來", "每個月房租不能超過一萬二", "媽媽喝牛奶會拉肚子"
SAI_YES, SAI_NO = (body_limit_mark(limit, MARKED_BY_SAI) for limit in (True, False))


class FakeRouter(Fake):
    def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
        answer = super().generate_request(request, task_type, **kw)
        answer.error = answer.error_code = None
        return answer


class Near(Service):
    """An entry with one of these words stands with the examples of a limit on what a person takes in."""

    def _vector(self, text: str) -> list[float]:
        return super()._vector(text.replace("堅果", "花生") if text not in {t for g in ENTRIES for t in g} else text)


@pytest.mark.parametrize("category", ["CONSTRAINT", "PROFILE", "PREFERENCE"])
def test_a_limit_that_no_word_names_comes_with_dinner_whatever_its_category(category) -> None:
    store = PersonalContextStore(persist=False)
    store.create(category=category, title="堅果", content=NUTS, workspace_id=WORKSPACE)
    store.create(category="CONSTRAINT", title="房租", content=BUDGET, workspace_id=WORKSPACE)
    items = store.list_active(workspace_id=WORKSPACE)
    retriever = _retriever(Near())
    for question, comes in ((DINNER, [NUTS]), ("店面的燈要換哪一種", [])):
        bearing = retriever.bearing(question, items_to_rank(items))
        chosen = select_relevant_context(items, request_text=question, bearing=bearing)
        assert [i.content for i in chosen] == comes


def _store(tmp_path=None, *texts: str) -> PersonalContextStore:
    store = PersonalContextStore(persist=tmp_path is not None, persist_dir=tmp_path)
    for text in texts or (NUTS, BUDGET, MUM):
        store.create(category="CONSTRAINT", title=text[:4], content=text, workspace_id=WORKSPACE)
    return store


ANSWER = {NUTS: True, BUDGET: False, MUM: None}


def _marks(request: Any) -> str:
    rows = [json.loads(line) for line in request.prompt.split("\n")[1:]]
    marks = [{"n": r["n"], "body_limit": next((m for t, m in ANSWER.items() if t in r["text"]), False)} for r in rows]
    return json.dumps({"marks": marks})


def _consent(store: PersonalContextStore, router: Any) -> dict[str, Any]:
    shown = limit_marks.state(store, router, WORKSPACE)["preview"]
    return {"consent": {k: shown[k] for k in ("purpose", "provider", "egress_host", "models", "scope")}}


def _run(store: PersonalContextStore, router: Any) -> dict[str, Any]:
    return _wait(store, limit_marks.start(store, router, WORKSPACE, _consent(store, router))["id"])


def _wait(store: PersonalContextStore, run_id: str) -> dict[str, Any]:
    for _ in range(400):
        seen = limit_marks.job(store, run_id)
        assert seen is not None
        if seen["state"] != "running":
            return seen
        time.sleep(0.02)
    raise AssertionError("still running")


def _held(store: PersonalContextStore) -> dict[str, Any]:
    return {i.content: i.body_limit for i in store.list_active(workspace_id=WORKSPACE)}


def test_the_preview_counts_the_entries_and_names_the_service_and_sends_nothing() -> None:
    store = _store(None, NUTS, BUDGET, "對花生過敏")
    store.create(
        category="CONSTRAINT", title="腰", content="腰直不起來", body_limit=SAI_NO, workspace_id=WORKSPACE
    )  # has a mark
    store.create(category="CONSTRAINT", title="猜測", content="好像怕辣", origin="INFERRED", workspace_id=WORKSPACE)
    router = FakeRouter(_marks)
    shown = limit_marks.state(store, router, WORKSPACE)["preview"]
    assert (shown["ok"], shown["entries"], shown["calls"], shown["provider"]) == (True, 2, 1, "fakeprov")
    assert {"egress_host", "local", "models", "tokens_est"} <= shown.keys()
    assert router.requests == []


def test_the_model_marks_and_an_entry_with_an_answer_is_not_sent_again(tmp_path) -> None:
    store, router = _store(tmp_path), FakeRouter(_marks)
    done = _run(store, router)
    assert (done["state"], done["answered"], done["limits"]) == ("done", 3, 1)
    assert _held(store) == {NUTS: SAI_YES, BUDGET: SAI_NO, MUM: None}
    assert [i.content for i in limit_marks.to_confirm(store, WORKSPACE)] == [NUTS]
    again = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert _held(again) == _held(store)
    assert limit_marks.to_mark(again, WORKSPACE) == []
    (mum,) = [i for i in again.list_active(workspace_id=WORKSPACE) if i.content == MUM]
    changed = again.update_supersede(mum.id, content=NUTS)
    assert limit_marks.to_mark(again, WORKSPACE) == [changed], "the answer was about the old text"
    assert BODY_LIMIT_RULE in str(router.requests[0].system) and BODY_LIMIT_RULE in ROUTING_SYSTEM_PROMPT


def test_a_mark_of_sai_takes_no_entry_out_of_a_prompt_and_the_person_settles_it() -> None:
    texts = ("對花生過敏的東西晚餐別放", "晚餐的房租")
    store = _store(None, *texts)
    before = {
        i.content for i in select_relevant_context(store.list_active(workspace_id=WORKSPACE), request_text=DINNER)
    }
    store.take_limit_answers(
        {i.id: (personal_context.claim_key(i), False, 0) for i in store.list_active(workspace_id=WORKSPACE)}
    )
    after = {i.content for i in select_relevant_context(store.list_active(workspace_id=WORKSPACE), request_text=DINNER)}
    assert before <= after
    store = _store()
    _run(store, FakeRouter(_marks))
    (nuts,) = limit_marks.to_confirm(store, WORKSPACE)
    store.mark_body_limit(nuts.id, True, by=MARKED_BY_PERSON)
    assert limit_marks.to_confirm(store, WORKSPACE) == []


def _without_the_last(request: Any) -> str:
    return json.dumps({"marks": json.loads(_marks(request))["marks"][:-1]})


@pytest.mark.parametrize("reply", ["", "not json", _without_the_last, '{"marks": [{"n": 1, "body_limit": "yes"}]}'])
def test_an_answer_that_leaves_an_entry_out_changes_nothing_and_the_button_works_again(tmp_path, reply) -> None:
    store = _store(tmp_path)
    rows = store.file_path().read_bytes()
    failed = _run(store, FakeRouter(reply))
    assert (failed["state"], failed["error"]) == ("failed", "no_answer")
    assert store.file_path().read_bytes() == rows
    assert _run(store, FakeRouter(_marks))["state"] == "done"


def test_a_later_call_that_fails_drops_the_answers_of_the_first(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(limit_marks, "BATCH", 2)
    store = _store(tmp_path)
    rows = store.file_path().read_bytes()

    class Down(FakeRouter):
        def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
            if self.requests:
                return SimpleNamespace(
                    status="error", text="", error="x", error_code="PROVIDER_ERROR", model="m", provider="fakeprov"
                )
            return super().generate_request(request, task_type, **kw)

    failed = _run(store, Down(_marks))
    assert (failed["state"], failed["error"], failed["done"], failed["total"]) == ("failed", "model_failed", 1, 2)
    assert store.file_path().read_bytes() == rows


class Slow(FakeRouter):
    """Answers when it is let go."""

    def __init__(self, reply: Any) -> None:
        super().__init__(reply)
        self.asked, self.go = threading.Event(), threading.Event()

    def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
        self.asked.set()
        assert self.go.wait(20)
        return super().generate_request(request, task_type, **kw)


def test_a_run_that_is_stopped_changes_nothing_and_only_one_runs(tmp_path) -> None:
    store, router = _store(tmp_path), Slow(_marks)
    rows = store.file_path().read_bytes()
    run_id = limit_marks.start(store, router, WORKSPACE, _consent(store, router))["id"]
    assert router.asked.wait(20)
    with pytest.raises(ClaimError, match="marks_running"):
        limit_marks.start(store, router, WORKSPACE, _consent(store, router))
    limit_marks.cancel(store, run_id)
    router.go.set()
    assert _wait(store, run_id)["state"] == "cancelled"
    assert store.file_path().read_bytes() == rows


def test_an_entry_changed_or_deleted_or_marked_while_the_model_reads_keeps_what_the_person_did() -> None:
    store, router = _store(), Slow(_marks)
    budget, mum, nuts = sorted(store.list_active(workspace_id=WORKSPACE), key=lambda i: [BUDGET, MUM].count(i.content))[
        ::-1
    ]
    by_text = {i.content: i for i in (budget, mum, nuts)}
    run_id = limit_marks.start(store, router, WORKSPACE, _consent(store, router))["id"]
    assert router.asked.wait(20)
    store.mark_body_limit(by_text[NUTS].id, False, by=MARKED_BY_PERSON)
    store.deactivate(by_text[MUM].id)
    changed = store.update_supersede(by_text[BUDGET].id, content="房租漲到兩萬")
    router.go.set()
    assert _wait(store, run_id)["answered"] == 0
    assert _held(store) == {NUTS: body_limit_mark(False, MARKED_BY_PERSON), changed.content: None}


def test_a_write_that_fails_leaves_no_mark(monkeypatch, tmp_path) -> None:
    store = _store(tmp_path)

    def full(*_a: Any) -> bool:
        raise OSError("disk full")

    monkeypatch.setattr(personal_context, "append_jsonl_lines", full)
    assert _run(store, FakeRouter(_marks))["error"] == "not_saved"
    assert set(_held(store).values()) == {None}
    with pytest.raises(PersistenceError):
        store.create(category="GOAL", title="t", content="c", workspace_id=WORKSPACE)


def test_after_no_answer_the_next_preview_names_the_next_service() -> None:
    class Two(FakeRouter):
        def eligible_providers(self, **_kw: Any) -> list[str]:
            return ["first", "second"]

        def active_answer_route(self, *, exclude: frozenset[str] = frozenset(), **_kw: Any) -> Any:
            return next(({"provider": p, "model": "m"} for p in ("first", "second") if p not in exclude), None)

        def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
            self.answers_as = kw["provider"]
            return super().generate_request(request, task_type, **kw)

    store = _store()
    named = []
    for _ in range(3):
        named.append(limit_marks.state(store, Two(""), WORKSPACE)["preview"]["provider"])
        _run(store, Two(""))
    assert named == ["first", "second", "first"]


def test_the_route_refuses_another_consent_and_runs_the_agreed_one(tmp_path, monkeypatch) -> None:
    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    router = FakeRouter(_marks)
    monkeypatch.setattr(core, "router", router)
    core.personal_context.create(category="CONSTRAINT", title="堅果", content=NUTS, workspace_id=core.workspace_id)
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/context/limit-marks"
        status, shown = _get(url)
        assert (status, shown["preview"]["entries"], shown["to_confirm"], shown["job"]) == (200, 1, [], None)
        consent = {k: shown["preview"][k] for k in ("purpose", "provider", "egress_host", "models", "scope")}
        assert _post(url, {})[0] == 400
        assert _post(url, {"consent": consent, "entries": ["ctx_1"]})[0] == 400
        status, refused = _post(url, {"consent": {**consent, "egress_host": "elsewhere.example"}})
        assert (status, refused["reason"]) == (409, "egress_host_changed")
        core.personal_context.create(
            category="CONSTRAINT", title="房租", content=BUDGET, workspace_id=core.workspace_id
        )
        status, refused = _post(url, {"consent": consent})
        assert (status, refused["reason"]) == (409, "scope_changed")
        assert router.requests == []
        consent["scope"] = _get(url)[1]["preview"]["scope"]
        status, begun = _post(url, {"consent": consent})
        assert status == 202
        _wait(core.personal_context, begun["job"]["id"])
        status, seen = _get(f"{url}/{begun['job']['id']}")
        assert (status, seen["job"]["state"], seen["job"]["limits"]) == (200, "done", 1)
        assert [i["content"] for i in _get(url)[1]["to_confirm"]] == [NUTS]
        assert _get(f"{url}/other")[0] == 404 and _post(f"{url}/other/cancel", {})[0] == 404
        assert _post(url, {"consent": consent})[1]["error"] == "nothing_to_mark"
    finally:
        httpd.shutdown()
