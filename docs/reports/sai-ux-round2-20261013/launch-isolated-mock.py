"""Second-round isolated UI Runtime, synthetic fixtures and MOCK provider only."""
import os
import sys
import json
from pathlib import Path

repo = Path(__file__).resolve().parents[3]
scratch = repo / "ui/node_modules/.cache/sai-ux-round2-runtime"
scratch.mkdir(parents=True, exist_ok=True)
assert scratch.resolve().is_relative_to((repo / "ui/node_modules/.cache").resolve())
for name in list(os.environ):
    if any(part in name.upper() for part in ("API_KEY", "TOKEN", "SECRET")):
        os.environ.pop(name, None)
os.environ.update(SAI_ROOT=str(scratch), SAI_REAL_ROOT=str(repo), SAI_REQUIRE_ISOLATED_ROOT="1", SAI_WORKSPACE_ID="workspace.sai-ux-round2-mock", SAI_PREFER_MOCK="1")
(scratch / "config").mkdir(exist_ok=True)
(scratch / "config/sai.yaml").write_text("world: {enabled: false}\ngrowth: {enabled: false}\nread_now: {enabled: false, youtube_model_transcript: false}\nresearch: {search: {enabled: false}}\n", encoding="utf-8")
(scratch / "config/models.yaml").write_text("providers:\n  mock: {type: mock, enabled: true}\nvision: {enabled: false, allow_fallback: false, routes: []}\n", encoding="utf-8")
sys.path.insert(0, str(repo))
from sai.paths import assert_isolated_root
assert_isolated_root()
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore

workspace = os.environ["SAI_WORKSPACE_ID"]
owner = UniverseRef.for_workspace(workspace)
knowledge = KnowledgeCandidateStore(persist=True)
domains = DomainCandidateStore(persist=True)
placements = DomainPlacementStore(persist=True)
seed_manifest = scratch / "mock-fixture-manifest.json"
if not seed_manifest.exists():
    keys = {}
    # Dense list demonstrates the original hidden inspector on real Runtime records.
    for index in range(45):
        ident = f"cand_uxround2_mock_dense_{index:02}"
        name = f"MOCK QA {index:02} · calm workspace test concept / 安靜工作區測試概念"
        candidate = KnowledgeCandidate(id=ident, kind=CandidateKind.CONCEPT, owner=owner, title=name,
            payload={"canonical_name": name, "summary": "MOCK synthetic UI fixture. No article or video was read. " * (20 if index == 0 else 1)},
            provenance={"origin": "USER_STATEMENT", "support": "MOCK synthetic UI fixture, no real source", "run_id": "MOCK-UX-ROUND2"},
            metadata={"MOCK": True, "fixture": "WORLD-UI-002 synthetic governance QA"})
        knowledge.append(candidate)
    for locale in ("zh", "en"):
        for mode in ("desktop", "mobile"):
            prefix = f"MOCK {mode}-{locale}"
            for action in ("confirm", "reject", "placement"):
                ident = f"cand_uxround2_{mode}_{locale}_{action}"
                name = f"{prefix} {action} / 測試概念"
                knowledge.append(KnowledgeCandidate(id=ident, kind=CandidateKind.CONCEPT, owner=owner, title=name,
                    payload={"canonical_name": name, "summary": "MOCK synthetic governance fixture. No real person/source."},
                    provenance={"origin": "USER_STATEMENT", "support": "MOCK UI fixture"}, metadata={"MOCK": True}))
                keys[f"{mode}-{locale}-{action}"] = ident
            for action in ("rename", "reject"):
                label = f"{prefix} domain-{action} / 測試領域"
                domain = domains.form_or_reinforce(workspace_id=workspace, label=label,
                    observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"MOCK-{mode}-{locale}-{action}", reason="MOCK UI QA fixture, explicit synthetic label", explicit_user_named=True))
                keys[f"{mode}-{locale}-domain-{action}"] = domain.id
            placements.attach(workspace_id=workspace, knowledge_ref=keys[f"{mode}-{locale}-placement"], domain_ref=keys[f"{mode}-{locale}-domain-rename"])
    seed_manifest.write_text(json.dumps({"label": "MOCK synthetic fixtures", "workspace_id": workspace, "knowledge_dense_count": 45, "keys": keys}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"MOCK_ONLY_ISOLATED Runtime=127.0.0.1:8792 root={scratch} workspace={workspace}; no provider keys, no Owner data, growth/world/read-now/search disabled", flush=True)
from sai.runtime.server import serve
serve(host="127.0.0.1", port=8792, prefer_mock=True)
