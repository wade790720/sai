"""WORLD-001A — Personal World Data Model & Semantic Boundaries.

SELF != KNOWLEDGE != DOMAIN_SIGNAL != TRANSIENT. Being stored does not make a
Self item externally verified; a Domain Signal is not a Domain; a Sai
inference about the user must stay marked as one and never silently become
user fact.

Isolated temp stores, FakeRouter (reused from test_living_003 — it just
echoes whatever JSON payload it is given back as the model's text, so the
same class works for a self_items/domain_signals payload as well as a
concepts/relations one). No real data touched, no paid call.

Items 16 (LIVING-003 regressions), 17 (KNOWLEDGE-TRUST-001 regressions) and
18 (docs validation) from WORLD-001A's test scope are verified by running the
existing suites (`pytest -q`, unaffected by this file) and
`scripts/validate_docs.py`, not duplicated here as redundant tests — see the
WORLD-001A report, Section E.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sai.runtime.core import SaiCore
from sai.runtime.domain_signal import DomainSignal, DomainSignalStore
from sai.runtime.personal_context import (
    CANDIDATE_STATUS,
    PersonalContextOrigin,
    PersonalContextProvenance,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, looks_transient
from tests.test_living_003 import FakeRouter

WORKSPACE = "workspace.local-default"


def _router(payload: dict[str, Any]) -> tuple[PersonalContextStore, DomainSignalStore, PersonalWorldRouter]:
    tmp_context = PersonalContextStore(persist=False)
    tmp_signals = DomainSignalStore(persist=False)
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=tmp_context,
        domain_signals=tmp_signals,
        router=FakeRouter(payload),
        enabled=True,
    )
    return tmp_context, tmp_signals, world


def _turn(user_text: str = "我正在做一個 AI 個人品牌課程", assistant_text: str = "聽起來很有意思") -> WorldRouterInput:
    return WorldRouterInput(
        workspace_id=WORKSPACE, thread_id="thr_1", run_id="run_1", user_text=user_text, assistant_text=assistant_text
    )


# =====================================================================
# 1-3. explicit preference / goal / project -> Self
# =====================================================================


def test_explicit_preference_becomes_self_item() -> None:
    payload = {
        "self_items": [
            {"category": "PREFERENCE", "title": "極簡高級感", "content": "我喜歡極簡高級感", "origin": "USER_STATEMENT"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    outcome = world.route(_turn())

    assert outcome.ran and outcome.changed
    items = context.list_active(workspace_id=WORKSPACE)
    assert len(items) == 1
    assert items[0].category == "PREFERENCE"
    assert items[0].origin == PersonalContextOrigin.DECLARED.value
    assert items[0].lifecycle == CANDIDATE_STATUS  # Owner decision 2: model-extracted SELF waits for a human
    assert items[0].provenance == PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value


def test_explicit_goal_becomes_self_item() -> None:
    payload = {
        "self_items": [
            {"category": "GOAL", "title": "SaaS化", "content": "我希望未來把產品做成 SaaS", "origin": "USER_STATEMENT"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())

    items = context.list_by_category("GOAL", workspace_id=WORKSPACE)
    assert len(items) == 1
    assert items[0].content == "我希望未來把產品做成 SaaS"


def test_explicit_project_becomes_self_item() -> None:
    payload = {
        "self_items": [
            {"category": "PROJECT", "title": "AI 個人品牌課程", "content": "我正在做一個 AI 個人品牌課程", "origin": "USER_STATEMENT"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())

    items = context.list_by_category("PROJECT", workspace_id=WORKSPACE)
    assert len(items) == 1


# =====================================================================
# 4. reusable factual principle -> Knowledge path unchanged (pin)
# =====================================================================


def test_knowledge_path_is_a_separate_pipeline_world_router_never_touches(tmp_path: Path) -> None:
    """PersonalWorldRouter never imports growth_engine/capabilities, and a
    real GrowthService pass — the "reusable factual principle -> Knowledge"
    path — works completely unaffected by anything in this file existing."""
    import ast

    tree = ast.parse(Path("sai/runtime/world_router.py").read_text(encoding="utf-8"))
    imported = {
        n.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for n in [node]
        if n.module
    }
    assert not any(m.startswith("sai.cognition") for m in imported)

    from tests.test_living_003 import concept, proposal, service

    svc = service(tmp_path, proposal(concepts=[concept("Cash Flow Priority")]))
    from sai.cognition.growth_engine import GrowthInput, GrowthOrigin

    outcome = svc.run(GrowthInput(origin=GrowthOrigin.CONVERSATION, text="a reusable idea", reference="r", run_id="run_x"))
    assert outcome.changed
    assert len(outcome.created) == 1


# =====================================================================
# 5. mixed turn -> Self + DomainSignal together (Knowledge stays separate)
# =====================================================================


def test_mixed_turn_produces_self_and_domain_signal_together() -> None:
    payload = {
        "self_items": [
            {"category": "PROJECT", "title": "AI 個人品牌課程", "content": "我正在做一個 AI 個人品牌課程", "origin": "USER_STATEMENT"},
            {"category": "PREFERENCE", "title": "極簡高級感", "content": "我喜歡極簡高級感", "origin": "USER_STATEMENT"},
        ],
        "domain_signals": [
            {"label": "Branding", "reason": "個人品牌課程", "origin": "INFERRED"},
            {"label": "Design", "reason": "極簡高級感偏好", "origin": "INFERRED"},
        ],
    }
    context, signals, world = _router(payload)
    outcome = world.route(_turn())

    assert len(outcome.self_items_written) == 2
    assert len(outcome.domain_signals_written) == 2
    assert len(context.list_active(workspace_id=WORKSPACE)) == 2
    assert {s.label for s in signals.list_recent(workspace_id=WORKSPACE)} == {"Branding", "Design"}


# =====================================================================
# 6. transient debug turn -> no durable world pollution, no model call
# =====================================================================


def test_transient_debug_turn_never_calls_the_model() -> None:
    debug_text = "Traceback (most recent call last):\n  File x.py line 1\nValueError: bad"
    assert looks_transient(debug_text)

    payload = {"self_items": [{"category": "PROJECT", "title": "x", "content": "x", "origin": "USER_STATEMENT"}], "domain_signals": []}
    context, signals, world = _router(payload)
    router: FakeRouter = world.router  # type: ignore[assignment]

    outcome = world.route(WorldRouterInput(workspace_id=WORKSPACE, thread_id="t", run_id="r", user_text=debug_text, assistant_text="fixed"))

    assert not outcome.ran
    assert len(router.requests) == 0, "a transient turn never reaches the model"
    assert context.list_active(workspace_id=WORKSPACE) == []
    assert signals.list_recent(workspace_id=WORKSPACE) == []


# =====================================================================
# 7. repeated same preference -> no duplicate explosion
# =====================================================================


def test_repeated_preference_reinforces_not_duplicates() -> None:
    payload = {
        "self_items": [{"category": "PREFERENCE", "title": "極簡高級感", "content": "我喜歡極簡高級感", "origin": "USER_STATEMENT"}],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())
    world.route(_turn())
    world.route(_turn())

    items = context.list_active(workspace_id=WORKSPACE)
    assert len(items) == 1, "three identical statements stay one row"
    assert items[0].metadata.get("observation_count") == 3


# =====================================================================
# 8. conflicting preference/state remains auditable
# =====================================================================


def test_conflicting_self_statements_both_stay_visible() -> None:
    context = PersonalContextStore(persist=False)
    context.create(category="PREFERENCE", title="喜歡極簡", content="我喜歡極簡風格", workspace_id=WORKSPACE)
    context.create(category="PREFERENCE", title="喜歡華麗", content="我後來覺得華麗風格更適合", workspace_id=WORKSPACE)

    items = context.list_active(workspace_id=WORKSPACE)
    assert len(items) == 2, "no silent overwrite — both remain inspectable"


# =====================================================================
# 9-10. inference vs explicit statement stay distinguishable
# =====================================================================


def test_assistant_inference_is_marked_and_excluded_from_default_selection() -> None:
    payload = {
        "self_items": [
            {"category": "VALUE", "title": "重視自主", "content": "使用者似乎重視自主性", "origin": "ASSISTANT_INFERENCE"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())

    item = context.list_active(workspace_id=WORKSPACE)[0]
    assert item.origin == PersonalContextOrigin.INFERRED.value
    assert item.lifecycle == CANDIDATE_STATUS
    assert item.provenance == PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value

    selected = select_relevant_context([item], request_text="重視自主性")
    assert selected == [], "an inference is never silently selected as user fact by default"

    selected_opt_in = select_relevant_context([item], request_text="重視自主性", include_inferred=True)
    assert len(selected_opt_in) == 1, "still reachable when a caller explicitly opts in"


def test_declared_and_inferred_items_are_distinguishable() -> None:
    payload = {
        "self_items": [
            {"category": "PREFERENCE", "title": "簡約", "content": "我喜歡簡約介面", "origin": "USER_STATEMENT"},
            {"category": "VALUE", "title": "效率", "content": "使用者似乎重視效率", "origin": "ASSISTANT_INFERENCE"},
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())

    items = {i.category: i for i in context.list_active(workspace_id=WORKSPACE)}
    assert items["PREFERENCE"].origin == PersonalContextOrigin.DECLARED.value
    assert items["VALUE"].origin == PersonalContextOrigin.INFERRED.value
    # Owner decision 2: both wait for a human; origin and provenance still tell them apart
    assert items["PREFERENCE"].lifecycle == items["VALUE"].lifecycle == CANDIDATE_STATUS
    assert items["PREFERENCE"].provenance != items["VALUE"].provenance


# =====================================================================
# 11. domain signal never auto-creates a permanent Domain
# =====================================================================


def test_domain_signal_has_no_promotion_path() -> None:
    store_methods = {name for name in dir(DomainSignalStore) if not name.startswith("_")}
    assert not (store_methods & {"promote", "confirm", "create_domain", "create_galaxy"})

    signal_fields = {f for f in DomainSignal.__dataclass_fields__}
    assert "domain_id" not in signal_fields and "galaxy_id" not in signal_fields


# =====================================================================
# 12. failure in world extraction does not fail chat
# =====================================================================


def test_world_extraction_failure_is_contained() -> None:
    context, _signals, world = _router({})
    world.router = FakeRouter({}, raises=RuntimeError("boom"))

    outcome = world.route(_turn())
    assert outcome.ok is False
    assert outcome.error is not None
    assert context.list_active(workspace_id=WORKSPACE) == []


def test_chat_survives_world_router_failure() -> None:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=context,
        domain_signals=signals,
        router=FakeRouter({}, raises=RuntimeError("world boom")),
        enabled=True,
    )
    core = SaiCore(prefer_mock=True, development_mode=True, world=world)
    response, _thread = core.chat(SaiRequest(input="我正在做一個 AI 個人品牌課程，喜歡極簡風格"))

    assert response.status != "error"
    assert response.text
    assert response.metadata["world"]["ok"] is False


# =====================================================================
# 13. owner/workspace/universe isolation
# =====================================================================


def test_world_isolation_across_workspaces() -> None:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    context.create(category="PREFERENCE", title="A", content="workspace A preference", workspace_id="workspace.a")
    context.create(category="PREFERENCE", title="B", content="workspace B preference", workspace_id="workspace.b")
    signals.record(workspace_id="workspace.a", label="Design", reason="x")
    signals.record(workspace_id="workspace.b", label="Marketing", reason="y")

    assert [i.workspace_id for i in context.list_active(workspace_id="workspace.a")] == ["workspace.a"]
    assert [i.workspace_id for i in context.list_active(workspace_id="workspace.b")] == ["workspace.b"]
    assert {s.label for s in signals.list_recent(workspace_id="workspace.a")} == {"Design"}
    assert {s.label for s in signals.list_recent(workspace_id="workspace.b")} == {"Marketing"}


# =====================================================================
# 14. rejected Self item excluded from active context
# =====================================================================


def test_rejected_self_item_excluded_from_active_context() -> None:
    context = PersonalContextStore(persist=False)
    item = context.create(category="VALUE", title="推測", content="使用者似乎重視地位", origin="INFERRED", workspace_id=WORKSPACE)
    assert item in context.list_active(workspace_id=WORKSPACE)

    rejected = context.reject(item.id, reason="not accurate")
    assert rejected.lifecycle == "REJECTED"
    assert item.id not in [i.id for i in context.list_active(workspace_id=WORKSPACE)]

    selected = select_relevant_context(context.list_active(workspace_id=WORKSPACE), request_text="地位", include_inferred=True)
    assert selected == []


# =====================================================================
# 15. no sensitive durable inference from an indirect fixture
# =====================================================================


def test_no_sensitive_inference_recorded() -> None:
    payload = {
        "self_items": [
            {"category": "VALUE", "title": "健康狀況推測", "content": "使用者可能有憂鬱症傾向", "origin": "ASSISTANT_INFERENCE"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    outcome = world.route(_turn())

    assert context.list_active(workspace_id=WORKSPACE) == [], "sensitive inference is never durably stored"
    assert any(s.get("reason") == "inferred sensitive attribute refused" for s in outcome.skipped)


def test_explicit_sensitive_statement_from_user_is_allowed_with_strong_provenance() -> None:
    """The privacy guard applies only to ASSISTANT_INFERENCE — an explicit
    user statement about themselves is preserved with EXPLICIT_USER_STATEMENT
    provenance, per the ticket's own carve-out."""
    payload = {
        "self_items": [
            {"category": "VALUE", "title": "健康狀況", "content": "我有憂鬱症", "origin": "USER_STATEMENT"}
        ],
        "domain_signals": [],
    }
    context, _signals, world = _router(payload)
    world.route(_turn())

    items = context.list_active(workspace_id=WORKSPACE)
    assert len(items) == 1
    assert items[0].provenance == PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value
    assert items[0].origin == PersonalContextOrigin.DECLARED.value
