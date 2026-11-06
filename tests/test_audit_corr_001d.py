"""AUDIT-CORR-001-D — the three blockers from the final reliability gate.

F01 (frontend half): a late response must not be applied after the user
     starts a new conversation. threadId alone cannot express this, because
     null -> null describes two different blank conversations.
F09: a provider that is privacy-allowed but NOT available must never be
     called. "exists in the registry" is not "can serve a request".
F15: a REPEAT activation publishes two live files with two independent
     replaces, so a failure between them leaves old bundle + new segments.

Everything here runs against temp directories, an isolated workspace root and
fake providers — nothing may touch real Sai user data or call a paid provider.
"""

from __future__ import annotations

import json
import subprocess
import textwrap
from pathlib import Path
from typing import Any

import pytest
import yaml

from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, promote_bundle
from sai.models.routing import ModelRouter
from sai.models.schema import CONFIGURATION_ERRORS, ModelRequest, ModelResponse
from sai.paths import get_sai_root

# =====================================================================
# F09 — privacy-allowed but unavailable
# =====================================================================

CLOUD = {"anthropic", "openai", "kimi", "groq", "qwen", "cloud_openai_compatible"}


class _FakeProvider:
    """A provider that records every generation attempt made against it."""

    def __init__(self, name: str, *, available: bool) -> None:
        self.name = name
        self.model = f"{name}-model"
        self._available = available
        self.calls: list[str] = []

    def available(self) -> bool:
        return self._available

    def configured(self) -> bool:
        return self._available

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        self.calls.append("generate_request")
        return ModelResponse(text="should never be produced", provider=self.name,
                             model=self.model, status="ok")

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        self.calls.append("generate")
        return self.generate_request(ModelRequest(prompt=prompt))


def _router_with(providers: dict[str, _FakeProvider], *, local_allow: list[str]) -> ModelRouter:
    router = ModelRouter()
    router.providers = dict(providers)  # type: ignore[assignment]
    router.config = {
        "privacy_preference": {
            "local_only": {"allow": list(local_allow)},
            "balanced": {"allow": sorted(providers)},
            "any": {"allow": sorted(providers)},
        },
        "latency_preference": {},
        "routing": {},
    }
    return router


def test_f09_allowed_but_unavailable_local_provider_is_never_called() -> None:
    """Contract: eligibility is privacy AND availability.

    Counterexample: the local provider is in the local_only allowlist and in
    the registry, but available() is False. It stayed in the executable
    fallback chain and generate_request() called it anyway.
    """
    local = _FakeProvider("local_openai_compatible", available=False)
    cloud_a = _FakeProvider("anthropic", available=True)
    cloud_o = _FakeProvider("openai", available=True)
    mock = _FakeProvider("mock", available=True)
    providers = {p.name: p for p in (local, cloud_a, cloud_o, mock)}

    # mock deliberately excluded from local_only, so the ONLY allowed
    # provider is the unavailable local one.
    router = _router_with(providers, local_allow=["local_openai_compatible"])

    response = router.generate_request(
        ModelRequest(prompt="private text that must never leave this machine"),
        privacy_requirement="local_only",
    )

    assert local.calls == [], f"an unavailable provider was called: {local.calls}"
    assert cloud_a.calls == [] and cloud_o.calls == [], "privacy constraint leaked to cloud"
    assert mock.calls == [], "mock is not in the allowlist and must not be used"
    assert response.status == "error"
    assert response.provider is None
    assert response.error_code in {c.value for c in CONFIGURATION_ERRORS}
    assert (response.metadata or {}).get("degraded") is True


def test_f09_available_local_provider_is_still_used() -> None:
    """Control: availability filtering must not starve a working provider."""
    local = _FakeProvider("local_openai_compatible", available=True)
    cloud = _FakeProvider("anthropic", available=True)
    providers = {p.name: p for p in (local, cloud)}
    router = _router_with(providers, local_allow=["local_openai_compatible"])
    # A local model that never answered is hidden from routing (MODEL-STATUS-LIVE-001).
    router.health.record_success("local_openai_compatible", "local", 1.0)

    response = router.generate_request(ModelRequest(prompt="hello"),
                                       privacy_requirement="local_only")

    assert local.calls, "the eligible local provider was not used"
    assert cloud.calls == [], "cloud was reached under local_only"
    assert response.status != "error"


def test_f09_balanced_routing_still_reaches_an_available_cloud_provider() -> None:
    """Control: the availability filter must not break ordinary routing."""
    cloud = _FakeProvider("anthropic", available=True)
    mock = _FakeProvider("mock", available=True)
    providers = {p.name: p for p in (cloud, mock)}
    router = _router_with(providers, local_allow=["mock"])

    chain = router._fallback_chain(
        provider=None, task_type="default", capability=None,
        latency_requirement="medium", privacy_requirement="balanced", complexity="low",
    )
    assert set(chain) & CLOUD, f"cloud unreachable under balanced: {chain}"


def test_f09_allowlist_naming_an_unknown_provider_still_fails_cleanly() -> None:
    """Retained from AUDIT-CORR-001-B: the zero-provider case must keep working."""
    cloud = _FakeProvider("anthropic", available=True)
    mock = _FakeProvider("mock", available=True)
    providers = {p.name: p for p in (cloud, mock)}
    router = _router_with(providers, local_allow=["provider_that_does_not_exist"])

    response = router.generate_request(ModelRequest(prompt="secret"),
                                       privacy_requirement="local_only")

    assert cloud.calls == [] and mock.calls == []
    assert response.status == "error"
    assert response.provider is None
    assert response.error_code in {c.value for c in CONFIGURATION_ERRORS}


# =====================================================================
# F15 — repeat activation must be all-or-nothing
# =====================================================================

SCOPE = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.activation")


def _stage(tmp_path: Path, name: str, text: str) -> Path:
    """A K-003A-shaped staging dir with one source and one segment.

    The staging directory NAME is fixed, because promote_bundle derives the
    activated bundle id (and therefore the destination filename) from it:
    `bundle.{kind}.{stage_dir.name}`. Re-staging into the same directory is
    what makes the second promotion a genuine REPEAT activation that
    overwrites the live files, rather than a second independent bundle.
    """
    stage = tmp_path / "stage_activation"
    stage.mkdir(parents=True, exist_ok=True)
    doc = {
        "id": "bundle.staging.activation", "version": "0.1",
        "title": f"Activation probe {name}", "description": "F15 probe",
        "created_at": "2026-09-16T00:00:00+08:00",
        "scope": {"kind": "staging", "id": "staging.activation"},
        "sources": [{"id": "source.activation", "type": "SOURCE", "source_kind": "ARTICLE",
                     "title": f"Activation probe {name}", "authors": [], "published_at": None}],
        "concepts": [],
    }
    (stage / "staged_bundle.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (stage / "segments.jsonl").write_text(json.dumps({
        "id": f"seg.{name}", "source_ref": "source.activation", "ordinal": 0,
        "text": text, "char_start": 0, "char_end": len(text)}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return stage


def _live(workspace_root: Path) -> tuple[list[str], str]:
    """(bundle titles, all segment text) as a fresh reader sees them."""
    store = WorkspaceKnowledgeStore(persist=True, persist_dir=workspace_root)
    bundles = store.list_bundles(scope_id=SCOPE.id)
    text = " ".join(
        s.text for b in bundles
        for s in store.get_segments_for_bundle(b.id, scope_id=SCOPE.id)
    )
    return [b.title for b in bundles], text


def test_f15_first_activation_failure_leaves_nothing_active(tmp_path: Path) -> None:
    """Retained: a failed FIRST activation must publish nothing."""
    stage = _stage(tmp_path, "a", "VERSION_A_TEXT alpha content")
    ws = tmp_path / "ws"
    ws.mkdir()

    real_write = Path.write_text

    def failing(self: Path, data, *a, **kw):
        if "segments" in self.name:
            raise OSError("injected: segment write failed")
        return real_write(self, data, *a, **kw)

    Path.write_text = failing  # type: ignore[method-assign]
    try:
        with pytest.raises(OSError):
            promote_bundle(stage, destination_scope=SCOPE, workspace_root=ws)
    finally:
        Path.write_text = real_write  # type: ignore[method-assign]

    assert [p.name for p in ws.rglob("*") if p.is_file()] == []
    titles, _ = _live(ws)
    assert titles == []


def test_f15_failed_repeat_activation_leaves_the_previous_version_live(tmp_path: Path) -> None:
    """Contract: a failed activation leaves the live view exactly as it was.

    Counterexample: publication was two independent replace() calls. With the
    segments replaced and the bundle replace failing, live Knowledge became
    old bundle metadata + NEW segments — a state that was never activated.
    """
    ws = tmp_path / "ws"
    ws.mkdir()

    promote_bundle(_stage(tmp_path, "a", "VERSION_A_TEXT alpha content"),
                   destination_scope=SCOPE, workspace_root=ws)
    titles_a, text_a = _live(ws)
    assert titles_a == ["Activation probe a"]
    assert "VERSION_A_TEXT" in text_a

    stage_b = _stage(tmp_path, "b", "VERSION_B_TEXT beta content")

    # Fail the SECOND live publication step, after the first has landed.
    real_replace = Path.replace
    state = {"publishes": 0}

    def failing_replace(self: Path, target):
        # Only count publications into the live scope directory, not the
        # backup/staging moves the implementation may make.
        is_publish = Path(target).parent == (ws / SCOPE.id) and self.suffix == ".tmp"
        if is_publish:
            state["publishes"] += 1
            if state["publishes"] == 2:
                raise OSError("injected: second live publish failed")
        return real_replace(self, target)

    Path.replace = failing_replace  # type: ignore[method-assign]
    try:
        with pytest.raises(OSError):
            promote_bundle(stage_b, destination_scope=SCOPE, workspace_root=ws)
    finally:
        Path.replace = real_replace  # type: ignore[method-assign]

    assert state["publishes"] >= 2, (
        "the probe never reached the second live publish — it did not exercise "
        f"the seam (publishes={state['publishes']})"
    )

    titles_after, text_after = _live(ws)
    assert titles_after == ["Activation probe a"], (
        f"live bundle metadata changed after a failed activation: {titles_after}")
    assert "VERSION_A_TEXT" in text_after, "version A's segments were lost"
    assert "VERSION_B_TEXT" not in text_after, (
        "version B's segments went live even though activation failed")

    leftovers = [p.name for p in ws.rglob("*") if p.is_file() and p.suffix in (".tmp", ".bak")]
    assert leftovers == [], f"orphan temporary state left on disk: {leftovers}"


def test_f15_successful_repeat_activation_replaces_both(tmp_path: Path) -> None:
    """Control: an unhindered repeat activation swaps bundle AND segments."""
    ws = tmp_path / "ws"
    ws.mkdir()

    promote_bundle(_stage(tmp_path, "a", "VERSION_A_TEXT alpha content"),
                   destination_scope=SCOPE, workspace_root=ws)
    promote_bundle(_stage(tmp_path, "b", "VERSION_B_TEXT beta content"),
                   destination_scope=SCOPE, workspace_root=ws)

    titles, text = _live(ws)
    assert titles == ["Activation probe b"], titles
    assert "VERSION_B_TEXT" in text
    assert "VERSION_A_TEXT" not in text, "stale segments survived a successful activation"
    assert [p.name for p in ws.rglob("*") if p.suffix in (".tmp", ".bak")] == []


# =====================================================================
# F01 — frontend conversation ownership
# =====================================================================

_UI = get_sai_root() / "ui"
_GUARD_TS = _UI / "src" / "features" / "home" / "conversationOwnership.ts"

_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const ts = require(process.argv[2]);
const src = fs.readFileSync(process.argv[3], 'utf8');
const js = ts.transpileModule(src, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const out = path.join(process.argv[4], 'guard.cjs');
fs.writeFileSync(out, js, 'utf8');
const guard = require(out);

const failures = [];
function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail ? ' -- ' + detail : ''));
}

// A. request started in thread A, user opens thread B, A's response lands.
check('A: opening another thread invalidates the in-flight response',
  guard.dispositionFor(
    { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_A' },
    { requestSeq: 1, conversationEpoch: 2, threadId: 'thr_B' },
  ).apply === false);

// B. THE null -> null case. Blank conversation, first message sent, user
//    presses "New" before the response arrives. The new blank conversation
//    also has threadId === null.
const blankFirstSend = { requestSeq: 1, conversationEpoch: 1, threadId: null };
const afterPressingNew = { requestSeq: 1, conversationEpoch: 2, threadId: null };
const dispB = guard.dispositionFor(blankFirstSend, afterPressingNew);
check('B: null -> null new conversation invalidates the in-flight response',
  dispB.apply === false, JSON.stringify(dispB));
check('B: the reason names the conversation change',
  dispB.apply === false && dispB.reason === 'conversation-changed',
  JSON.stringify(dispB));

// C. the newest request in the current conversation applies normally.
check('C: matching ownership applies',
  guard.dispositionFor(
    { requestSeq: 2, conversationEpoch: 2, threadId: null },
    { requestSeq: 2, conversationEpoch: 2, threadId: null },
  ).apply === true);
check('C: matching ownership applies in an established thread',
  guard.dispositionFor(
    { requestSeq: 5, conversationEpoch: 3, threadId: 'thr_A' },
    { requestSeq: 5, conversationEpoch: 3, threadId: 'thr_A' },
  ).apply === true);

// D. a superseded request is rejected even inside the same conversation.
check('D: a newer request supersedes an older one',
  guard.dispositionFor(
    { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_A' },
    { requestSeq: 2, conversationEpoch: 1, threadId: 'thr_A' },
  ).apply === false);
// D. thread identity is still checked -- the epoch must not be the only token.
check('D: a thread change alone is still rejected',
  guard.dispositionFor(
    { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_A' },
    { requestSeq: 1, conversationEpoch: 1, threadId: 'thr_B' },
  ).apply === false);

if (failures.length) {
  console.log('FAILURES:\n' + failures.join('\n'));
  process.exit(1);
}
console.log('ok');
"""


def test_f01_ui_conversation_ownership_guard(tmp_path: Path) -> None:
    """Contract: a response may only update the visible conversation when it
    still owns it — same request, same conversation generation, same thread.

    Counterexample: the guard compared requestSeq and threadId only. Sending
    the first message from a blank conversation captures threadId = null; the
    blank conversation created by "New" is ALSO null, so null == null let an
    abandoned thread be restored into it.

    No browser harness exists in this repo, so the production guard is a pure
    module and is exercised directly under node, transpiled with the pinned
    TypeScript that already ships in ui/node_modules.
    """
    typescript = _UI / "node_modules" / "typescript" / "lib" / "typescript.js"
    node = "node"
    if not typescript.is_file():
        pytest.skip("ui/node_modules/typescript is not installed")
    assert _GUARD_TS.is_file(), (
        f"the production ownership guard must exist as a pure module: {_GUARD_TS}")

    harness = tmp_path / "harness.cjs"
    harness.write_text(textwrap.dedent(_HARNESS), encoding="utf-8")

    result = subprocess.run(
        [node, str(harness), str(typescript), str(_GUARD_TS), str(tmp_path)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, (
        f"ownership guard failed:\n{result.stdout}\n{result.stderr}")


def test_f01_ui_send_handler_uses_the_ownership_guard() -> None:
    """The extracted guard is worthless if the component does not call it.

    AUDIT-CORR-001-E replaced the three loose refs this used to inspect with
    ConversationLifecycle, which owns the same tokens plus the pending
    request. The structural assertions therefore moved to
    test_audit_corr_001e.py::test_f01_sai_home_delegates_the_lifecycle_to_the_
    tested_object, where they are checked against that object AND backed by a
    test that drives the real request lifecycle rather than only reading the
    source. What is kept here is the part that is still this file's own: the
    component must not hand-roll ownership beside the shared predicate.
    """
    home = _UI / "src" / "features" / "home"
    # V4-M1: SaiHome's conversation logic moved unchanged into useConversation.ts.
    source = (home / "useConversation.ts").read_text(encoding="utf-8")

    # dispositionFor is still the predicate — it is now reached through the
    # lifecycle object rather than called inline.
    lifecycle = (_UI / "src" / "features" / "home" / "conversationOwnership.ts").read_text(
        encoding="utf-8")
    assert "dispositionFor(" in lifecycle, "the shared predicate must still exist"
    assert "dispositionFor(owned, this.current())" in lifecycle, (
        "ConversationLifecycle must decide ownership with the shared predicate, "
        "not a second implementation")

    assert "ConversationLifecycle" in source, "SaiHome must use the shared ownership object"

    # No hand-rolled ownership state alongside it, and no effect-based
    # mirroring — effect timing is what made the original guard unreliable.
    for legacy in ("requestSeqRef", "conversationEpochRef", "activeThreadRef"):
        assert legacy not in source, f"{legacy} duplicates state the lifecycle owns"
    assert "activeThreadRef.current = threadId" not in source
