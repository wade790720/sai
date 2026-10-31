"""AUDIT-CORR-001-B — the two remaining Reliability Freeze blockers.

F04: a failed durable write must never be visible as current canonical state,
     in ANY of the canonical stores (Personal Context was still ghosting).
F09: local_only with no eligible provider must return the normalized failure
     response, not crash.

Everything here uses tmp_path and fake providers. Nothing in this file may
touch the user's real Sai data directory or call a paid provider.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable

import pytest

from sai.errors import PersistenceError
from sai.models.routing import ModelRouter
from sai.models.schema import CONFIGURATION_ERRORS, ModelRequest
from sai.runtime.conversation import ConversationStore, MessageRole
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.proposal import AdjustmentProposal, ProposalStore
from sai.runtime.review import SelfReviewRecord, SelfReviewStore

# =====================================================================
# F04 — persistence truth across every canonical store
# =====================================================================


def _fail_jsonl_writes(monkeypatch) -> None:
    """Make every append to a .jsonl file fail, leaving reads working."""
    real_open = Path.open

    def guarded(self: Path, mode: str = "r", *args: Any, **kwargs: Any):
        if self.suffix == ".jsonl" and "a" in mode:
            raise OSError("disk full")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)


# Each case: name -> (build store, write a record, is the record visible?)
def _personal_context(d: Path):
    def build() -> Any:
        return PersonalContextStore(persist=True, persist_dir=d)

    def write(store: Any) -> None:
        store.create(category="preference", title="ghost", content="must not survive")

    def visible(store: Any) -> bool:
        return any(i.title == "ghost" for i in store.list_active())

    return build, write, visible


def _memory(d: Path):
    def build():
        return MemoryStore(persist=True, persist_dir=d)

    def write(store):
        store.append(
            MemoryRecord(
                kind=MemoryRecordKind.CASE.value,
                workspace_id=DEFAULT_WORKSPACE_ID,
                title="ghost",
                content="must not survive",
                status="OBSERVED",
            )
        )

    def visible(store):
        return any(r.title == "ghost" for r in store.list_recent(100))

    return build, write, visible


def _outcome(d: Path):
    def build():
        return OutcomeStore(persist=True, persist_dir=d)

    def write(store):
        store.append(
            OutcomeRecord(
                run_id="run_ghost",
                workspace_id=DEFAULT_WORKSPACE_ID,
                outcome_type="SUCCESS",
                result="SUCCESS",
                feedback="ghost",
            )
        )

    def visible(store):
        return any(o.feedback == "ghost" for o in store.list_recent(100))

    return build, write, visible


def _review(d: Path):
    def build():
        return SelfReviewStore(persist=True, persist_dir=d)

    def write(store):
        store.append(
            SelfReviewRecord(workspace_id=DEFAULT_WORKSPACE_ID, observation="ghost")
        )

    def visible(store):
        return any(r.observation == "ghost" for r in store.list_recent(100))

    return build, write, visible


def _proposal(d: Path):
    def build():
        return ProposalStore(persist=True, persist_dir=d)

    def write(store):
        store.append(
            AdjustmentProposal(workspace_id=DEFAULT_WORKSPACE_ID, observation="ghost")
        )

    def visible(store):
        return any(p.observation == "ghost" for p in store.list_recent(100))

    return build, write, visible


def _conversation_thread(d: Path):
    def build():
        return ConversationStore(persist=True, persist_dir=d)

    def write(store):
        store.create_thread(workspace_id=DEFAULT_WORKSPACE_ID, title="ghost")

    def visible(store):
        # The store-level listing has no empty-thread filtering (that lives in
        # SaiCore), so a ghost thread would show up here directly.
        return any(t.title == "ghost" for t in store.list_threads())

    return build, write, visible


def _conversation_message(d: Path):
    holder: dict[str, str] = {}

    def build():
        store = ConversationStore(persist=True, persist_dir=d)
        if "thread_id" not in holder:
            holder["thread_id"] = store.create_thread(
                workspace_id=DEFAULT_WORKSPACE_ID, title="carrier"
            ).id
        return store

    def write(store):
        store.append_message(
            thread_id=holder["thread_id"],
            role=MessageRole.USER.value,
            content="ghost message",
            workspace_id=DEFAULT_WORKSPACE_ID,
        )

    def visible(store):
        return any(
            m.content == "ghost message"
            for m in store.list_messages(holder["thread_id"], workspace_id=DEFAULT_WORKSPACE_ID)
        )

    return build, write, visible


STORE_CASES: dict[str, Callable[[Path], tuple]] = {
    "personal_context": _personal_context,
    "memory": _memory,
    "outcome": _outcome,
    "review": _review,
    "proposal": _proposal,
    "conversation_thread": _conversation_thread,
    "conversation_message": _conversation_message,
}


@pytest.mark.parametrize("store_name", sorted(STORE_CASES))
def test_f04_failed_persist_leaves_no_ghost_in_any_canonical_store(
    store_name: str, tmp_path: Path, monkeypatch
) -> None:
    """Contract: a write that failed to persist is not current state.

    Personal Context was still mutating RAM before the durable append, and
    even documented keeping the record visible "for this session" — which is
    precisely the two-truths defect: readable now, gone after restart.
    """
    directory = tmp_path / store_name
    directory.mkdir(parents=True, exist_ok=True)
    build, write, visible = STORE_CASES[store_name](directory)

    store = build()  # any setup writes happen before failure injection
    _fail_jsonl_writes(monkeypatch)
    with pytest.raises(PersistenceError):
        write(store)
    monkeypatch.undo()

    assert not visible(store), f"{store_name}: failed write is still visible in-process"

    reloaded = build()
    assert not visible(reloaded), f"{store_name}: reload disagrees with in-process truth"


def test_f04_successful_persist_is_still_visible_and_survives_reload(tmp_path: Path) -> None:
    """The ordering change must not stop successful writes being published."""
    d = tmp_path / "pc"
    store = PersonalContextStore(persist=True, persist_dir=d)
    store.create(category="preference", title="kept", content="this one succeeds")

    assert any(i.title == "kept" for i in store.list_active())
    assert any(i.title == "kept" for i in PersonalContextStore(persist=True, persist_dir=d).list_active())


# =====================================================================
# F09 — local_only with nothing eligible
# =====================================================================


def _spy_on_every_provider(router: ModelRouter) -> list[str]:
    """Record any provider the router actually invokes."""
    called: list[str] = []
    for name, provider in router.providers.items():
        for method in ("generate", "generate_request"):
            if not hasattr(provider, method):
                continue
            original = getattr(provider, method)

            def spy(*args: Any, _n: str = name, _o=original, **kwargs: Any):
                called.append(_n)
                return _o(*args, **kwargs)

            setattr(provider, method, spy)
    return called


CLOUD_PROVIDERS = {"anthropic", "openai", "kimi", "groq", "qwen", "cloud_openai_compatible"}


def test_f09_local_only_with_no_eligible_provider_returns_normalized_failure() -> None:
    """Contract: an unsatisfiable privacy constraint fails explicitly.

    The previous test could never reach this branch because `mock` is always
    in the local_only allowlist, which is exactly how a NameError shipped in
    the failure path itself.
    """
    router = ModelRouter()
    router.config = copy.deepcopy(router.config)
    # An allowlist naming only a provider that is not configured at all.
    router.config["privacy_preference"]["local_only"] = {"allow": ["nonexistent_local_box"]}
    called = _spy_on_every_provider(router)

    response = router.generate_request(
        ModelRequest(prompt="private text that must never leave this machine"),
        privacy_requirement="local_only",
    )

    assert called == [], f"no provider may be invoked, but these were: {called}"
    assert not (set(called) & CLOUD_PROVIDERS)
    assert response.status == "error"
    assert response.provider is None
    assert response.error_code in {c.value for c in CONFIGURATION_ERRORS}
    assert (response.metadata or {}).get("degraded") is True
    assert "local_only" in (response.error or "")


def test_f09_local_only_never_calls_cloud_and_mock_is_opt_in() -> None:
    """local_only never reaches cloud. MODEL-CHAIN-002: mock is not an automatic
    answer when local is down — pin provider=mock (or prefer_mock) to use it."""
    router = ModelRouter()
    called = _spy_on_every_provider(router)
    response = router.generate_request(
        ModelRequest(prompt="hello"), privacy_requirement="local_only"
    )
    assert not (set(called) & CLOUD_PROVIDERS), f"cloud leak: {called}"
    # Local endpoint typically unavailable in tests → explicit error, not silent mock.
    assert response.status == "error" and response.mock is False
    assert response.error_code in {c.value for c in CONFIGURATION_ERRORS}

    pinned = router.generate_request(
        ModelRequest(prompt="hello"), privacy_requirement="local_only", provider="mock"
    )
    assert pinned.status == "ok" and pinned.provider == "mock"
    assert not (set(called) & CLOUD_PROVIDERS)


def test_f09_balanced_routing_can_still_reach_cloud() -> None:
    router = ModelRouter()
    chain = router._fallback_chain(
        provider=None,
        task_type="default",
        capability=None,
        latency_requirement="medium",
        privacy_requirement="balanced",
        complexity="low",
    )
    assert set(chain) & CLOUD_PROVIDERS
