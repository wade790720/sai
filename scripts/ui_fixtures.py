"""Write one of three data scenarios (empty, sparse, heavy) into an isolated SAI_ROOT, for checking the UI.

    python scripts/ui_fixtures.py --scenario sparse --root .sai-fixtures/sparse
    python scripts/ui_fixtures.py --scenario heavy  --root .sai-fixtures/heavy --force

Everything goes through the real stores, so the files have the real format. No model is called and no key is written.
The text comes from a fixed seed; the same arguments give the same titles, text and shelves. Only timestamps
and message ids differ between runs. A root that already holds the same scenario is left alone unless --force.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
import time
import types
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SEED = 300
VERSION = 4
MARKER = ".sai-ui-fixture"
WS = "workspace.local-default"

#: scenario -> counts. Heavy asks for at least these numbers (SAI-300).
SCENARIOS: dict[str, dict[str, int]] = {
    "empty": dict(domains=0, sources=0, concepts=0, threads=0, context=0, world_domains=0, unknowns=0, claims=0),
    "sparse": dict(domains=1, sources=3, concepts=2, threads=1, context=3, world_domains=2, unknowns=0, claims=2),
    "heavy": dict(domains=40, sources=2000, concepts=120, threads=300, context=200, world_domains=40, unknowns=3, claims=60),
}
#: The label a fixture writes where a consented model would. Named so nobody reads it as a real model's answer.
FIXTURE_MODEL = "fixture/no-model"
#: Sources 0 and 1 (on two topics) disagree on a figure; the local contradiction pass finds it, no model involved.
CONTRADICTION = ("老苔酵種每 12 小時餵一次", "老苔酵種每 24 小時餵一次")
LANGUAGE = "zh-TW"
BATCH = 100  # CollectionService saves its whole state per staged file, so one big collection is quadratic.

_WORDS_ZH = "行銷 心理學 設計 資料 模型 學習 專案 習慣 閱讀 研究 寫作 時間 預算 健康 旅行 語言 投資 流程 團隊 品牌".split()
_WORDS_EN = "growth habit roadmap retention onboarding pricing feedback writing sprint ledger archive taste".split()
_WORDS_JA = "設計 学習 習慣 企画 読書 振り返り 計画 仕組み".split()
_EMOJI = "🌱 📚 🚀 🔥 🧠 ✍️ 🎯 🇹🇼 👩‍💻".split()


def _guard(root: Path) -> None:
    """The generator writes into root/data, so it must never be the person's own data."""
    from sai.paths import _canonical, _inside, real_data_dirs

    data = _canonical(root / "data")
    for real in real_data_dirs():
        if _inside(data, real) or _inside(real, data):
            raise SystemExit(f"refusing: {root} resolves to the person's real Sai data")


def _title(rng: random.Random, i: int, heavy: bool) -> str:
    pick = i % 10 if heavy else 0
    zh, en, ja = rng.choice(_WORDS_ZH), rng.choice(_WORDS_EN), rng.choice(_WORDS_JA)
    if pick == 1:
        return f"{en} 與 {zh} の{ja} {rng.choice(_EMOJI)}"
    if pick == 2:
        return f"{zh}" * 40 + f"（第 {i} 版）"  # one unbroken CJK run, the worst case for wrapping
    if pick == 3:
        return " ".join(rng.choice(_WORDS_EN) for _ in range(30)) + f" #{i}"
    if pick == 4:
        return "年度回顧"  # the same title on many sources
    if pick == 5:
        return f"{rng.choice(_EMOJI)}{rng.choice(_EMOJI)} {zh}筆記"
    return f"{zh}{en} {i:04d}"


def _body(rng: random.Random, i: int, heavy: bool) -> str:
    sentences = [f"這是第 {i} 份來源的第 {n} 段，談到{rng.choice(_WORDS_ZH)}與{rng.choice(_WORDS_ZH)}。"
                 f" About {rng.choice(_WORDS_EN)} and {rng.choice(_WORDS_EN)}。{rng.choice(_WORDS_JA)}についてのメモ。"
                 for n in range(1 + (i % 4))]
    if heavy and i % 25 == 0:
        sentences.append("很長的一段文字" * 400)  # one paragraph of ~2,800 characters
    if i < len(CONTRADICTION):
        sentences.append(CONTRADICTION[i] + "。")
    return "".join(f"<p>{s}</p>" for s in sentences)


def _html(title: str, body: str) -> bytes:
    safe = title.replace("&", "&amp;").replace("<", "&lt;")
    return f"<html><head><title>{safe}</title></head><body><h1>{safe}</h1>{body}</body></html>".encode("utf-8")


def _feed(data: bytes) -> Callable[[Callable[[bytes], None]], int]:
    def stream(sink: Callable[[bytes], None]) -> int:
        sink(data)
        return len(data)

    return stream


def _domain_names(count: int) -> list[str]:
    return [f"{_WORDS_ZH[i % len(_WORDS_ZH)]}{i + 1:02d}" for i in range(count)]


def _write_sources(rng: random.Random, spec: dict[str, int], heavy: bool, stores: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Stage the sources; returns source id -> (domain, topic) to shelve."""
    from sai.knowledge.ingestion import collection as col_mod

    # Collection ids come from secrets; seed them so source ids repeat between runs.
    real_secrets = col_mod.secrets
    col_mod.secrets = types.SimpleNamespace(token_hex=lambda n: rng.randbytes(n).hex())
    try:
        return _stage_all(rng, spec, heavy, stores)
    finally:
        col_mod.secrets = real_secrets


def _stage_all(rng: random.Random, spec: dict[str, int], heavy: bool, stores: dict[str, Any]) -> dict[str, tuple[str, str]]:
    service, library = stores["collections"], stores["library"]
    domains = _domain_names(spec["domains"])
    total = spec["sources"]
    shelves: dict[str, tuple[str, str]] = {}
    done = 0
    while done < total:
        count = min(BATCH, total - done)
        cid = service.create(WS, f"fixture-{done // BATCH:03d}")["id"]
        planned = []
        for k in range(count):
            i = done + k
            domain = domains[i % len(domains)]
            topic = f"主題{(i // len(domains)) % 5 + 1}"
            title = _title(rng, i, heavy)
            path = f"{domain}/{topic}/{i:05d}.html"
            service.add_file(cid, WS, path, _feed(_html(title, _body(rng, i, heavy))))
            planned.append((domain, topic))
        view = service.inventory(cid, WS)
        by_path = {item["original_path"]: item for item in view["items"] if item["status"] == "STAGED"}
        for k, (domain, topic) in enumerate(planned):
            item = by_path.get(f"{domain}/{topic}/{done + k:05d}.html")
            if item is None:
                continue
            sid = f"source.ingest.{item['run_id']}"
            shelves[sid] = (domain, topic)
        done += count
    return shelves


def _activate(stores: dict[str, Any], source_ids: list[str], every: int) -> int:
    """Promote every n-th staged source, so the library shows both active and shelved sources."""
    from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import promote_bundle

    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    n = 0
    for sid in source_ids[::every]:
        bundle = promote_bundle(sid.removeprefix("source.ingest."), destination_scope=scope)
        stores["library"].on_promoted(bundle)
        n += 1
    return n


def _write_concepts(rng: random.Random, count: int, source_ids: list[str]) -> None:
    """Writes the bundle file directly: WorkspaceKnowledgeStore has no public add-concept call.
    Same shape as its _write_bundle; these concepts write no change-log rows."""
    import yaml

    from sai.knowledge.models import Concept, KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import default_workspace_root, safe_scope_dir

    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    concepts = [
        Concept(id=f"concept.fixture.{n:04d}", canonical_name=f"{rng.choice(_WORDS_ZH)}{rng.choice(_WORDS_EN)} {n}",
                description=f"測試概念 {n}", source_refs=source_ids[n:n + 1])
        for n in range(count)
    ]
    bundle = KnowledgeBundle(id="bundle.workspace.fixture-concepts", scope=scope, title="fixture concepts",
                             concepts=concepts)
    folder = safe_scope_dir(default_workspace_root(), WS)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{bundle.id}.yaml").write_text(
        yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_threads(rng: random.Random, count: int, heavy: bool, store: Any, unknowns: int) -> None:
    """Answers cite a source, except the first message pair of the first `unknowns` threads: those stay unanswered."""
    for t in range(count):
        zh = rng.choice(_WORDS_ZH)
        title = f"關於{zh}的討論 {t}" if t % 7 else "很長的對話標題" * 15
        thread = store.create_thread(workspace_id=WS, title=title)
        for m in range(2 + t % 5):
            role = "user" if m % 2 == 0 else "assistant"
            text = f"第 {m} 句：{rng.choice(_WORDS_EN)} {zh} {rng.choice(_EMOJI)}。"
            unanswered = t < unknowns and m < 2
            if unanswered and role == "user":
                text = f"我該怎麼把{zh}做好？（第 {t} 題）"
            if heavy and t % 20 == 0 and role == "assistant":
                text += "很長的回答" * 600
            meta = {"citations": [{"source_id": "fixture"}]} if role == "assistant" and not unanswered else None
            store.append_message(thread_id=thread.id, workspace_id=WS, role=role, content=text, metadata=meta)


def _write_context(rng: random.Random, count: int, store: Any) -> None:
    cats = ["PREFERENCE", "GOAL", "PROJECT", "VALUE", "CONSTRAINT", "INTEREST", "PROFILE", "LANGUAGE"]
    for n in range(count):
        zh = rng.choice(_WORDS_ZH)
        title = f"{zh}偏好 {n}" if n % 9 else f"{zh}" * 30
        content = f"我在{zh}上的第 {n} 條脈絡。" * (1 + n % 6)
        if n % 3 == 2:
            # What an Instagram import writes: an inference waiting for the person's decision.
            store.create(category=("INTEREST", "VALUE", "PREFERENCE")[n // 3 % 3], title=title, content=content, origin="INFERRED", provenance="imported",
                         workspace_id=WS, metadata={"source": "collection_intake", "signals": ["instagram_export"],
                                                    "collection_path": f"instagram/instagram-2024-{1 + n % 12:02d}.md"})
        else:
            store.create(category=cats[n % len(cats)], title=title, content=content, workspace_id=WS)


def _world_plan(concepts: int, domains: int) -> list[list[int]]:
    """Per concept, the domain indexes it is placed in. Every 4th concept sits in two domains, which makes a link."""
    plan = []
    for n in range(concepts):
        own = n % domains
        placed = [own]
        if n % 4 == 0 and domains > 1:
            partner = (own + 1 + n // 4) % domains
            placed.append(partner if partner != own else (own + 1) % domains)
        plan.append(placed)
    return plan


def _write_world(spec: dict[str, int]) -> dict[str, int]:
    """Star-map domains, concepts and placements, through the stores the runtime writes them with."""
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
    from sai.cognition.universe import UniverseRef
    from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
    from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

    names = _domain_names(spec["world_domains"])
    domain_store, placement_store = DomainCandidateStore(persist=True), DomainPlacementStore(persist=True)
    candidates = KnowledgeCandidateStore(persist=True)
    domain_ids = [
        domain_store.form_or_reinforce(
            workspace_id=WS, label=name, observation=DomainObservation(
                SupportKind.EXPLICIT_USER_NAMED, f"fixture:{name}", reason="fixture", explicit_user_named=True)).id
        for name in names
    ]
    rng = random.Random(SEED + 1)
    plan = _world_plan(spec["concepts"], len(names)) if names else []
    for n, placed in enumerate(plan):
        title = f"{rng.choice(_WORDS_ZH)}{rng.choice(_WORDS_EN)} {n}"
        concept = candidates.append(KnowledgeCandidate(
            id=f"cand_fixture{n:04d}", kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title,
            payload={"canonical_name": title}, provenance={"origin": "USER_STATEMENT", "source_refs": []}))
        for d in placed:
            placement_store.record_or_reinforce(
                workspace_id=WS, knowledge_ref=concept.id, domain_ref=domain_ids[d],
                observation=PlacementObservation(SupportKind.EXPLICIT_USER_NAMED, f"fixture:{n}:{d}", reason="fixture",
                                                 explicit=True))
    links = {tuple(sorted(p)) for p in plan if len(p) > 1}
    return {"world_domains": len(names), "placements": sum(len(p) for p in plan), "links": len(links)}


def _write_topic_record(count: int, library: Any, shelves: dict[str, tuple[str, str]]) -> dict[str, int]:
    """Summary versions and claims on the first topic shelf, through the real stores. Claim n takes the n % 6-th
    state: candidate, confirmed with a fixture ENTAILED, disputed, rejected, archived, a 400-character candidate.
    The first two claims are the CONTRADICTION pair of sources 0 and 1, countered by the local pass."""
    from sai.knowledge.claims import MAX_TEXT, ClaimStore, EvidenceRef, counter_quote_check
    from sai.knowledge.contradictions import record_local
    from sai.runtime.support import SUPPORT_VERSION
    from sai.runtime.versions import add_version

    if not count or not shelves:
        return {"claims": 0, "versions": 0}
    first = next(iter(shelves.values()))
    same = [sid for sid, shelf in shelves.items() if shelf == first]
    others = [sid for sid, shelf in shelves.items() if shelf != first] or same
    core = types.SimpleNamespace(library=library, workspace_id=WS)
    texts = ["這個主題的來源談到學習與習慣。", "這個主題的來源談到學習、習慣與閱讀，第二次萃取多了閱讀。",
             "這個主題的來源談到學習、習慣與閱讀。新加入的來源補上寫作。", "四份來源都談到學習與習慣；閱讀與寫作各有一份。"]
    whys = ["first", "membership_changed", "source_changed", "regenerated"]
    versions = 0
    for n in range(2 if count < 10 else 4):
        versions += add_version(core, f"topic:{first[1]}", texts[n], whys[n], same, LANGUAGE) is not None

    def ref(sid: str, origin: str) -> tuple[EvidenceRef, str]:
        # Staged segments are dicts, active ones objects. The first segment with a comma is a body sentence.
        texts = [str((s.get("text") if isinstance(s, dict) else getattr(s, "text", "")) or "") for s in library.segments(sid)]
        text = next((t for t in texts if "，" in t), texts[-1])
        quote = text.split("，")[0][:60]
        page = library.page(sid) or {}
        return EvidenceRef(source_id=sid, quote=quote, independence_key=sid, source_rev=page.get("content_hash"),
                           context=text[:400], origin=origin), text

    store = ClaimStore.for_library(library)
    made = 0
    for sid, text in zip(list(shelves)[:len(CONTRADICTION)] if count >= len(CONTRADICTION) else [], CONTRADICTION):
        page = library.page(sid) or {}
        made += store.propose(text, [EvidenceRef(source_id=sid, quote=text, independence_key=sid, context=text + "。",
                                                 source_rev=page.get("content_hash"), origin="essence")],
                              [{"label": "SUPPORTED", "basis": "fixture"}]) is not None
    for n in range(count - made):
        evidence, _text = ref(same[n % len(same)], "essence")
        mark = "".join("甲乙丙丁戊己庚辛壬癸"[int(d)] for d in str(n))  # a numeral would fail the figure check
        text = f"{evidence.quote}（{mark}）"
        if n % 6 == 5:
            text = (text + "，" + "這是一條很長的主張" * 60)[:MAX_TEXT]
        claim = store.propose(text, [evidence], [{"label": "SUPPORTED", "basis": "fixture"}])
        if claim is None:
            continue
        made += 1
        kind = n % 6
        if kind in (1, 2):
            claim = store.act(claim.id, "confirm", claim.version)
            if kind == 1:
                store.set_support(claim.support[0].id, "ENTAILED", FIXTURE_MODEL, SUPPORT_VERSION)
            else:
                counter, source_text = ref(others[n % len(others)], "contradiction")
                claim = store.add_evidence(claim.id, "counter", counter,
                                           counter_quote_check(source_text, counter.quote, source_id=counter.source_id))
                store.set_support(claim.counter[-1].id, "CONTRADICTED", FIXTURE_MODEL, SUPPORT_VERSION)
        elif kind == 3:
            store.act(claim.id, "reject", claim.version)
        elif kind == 4:
            store.act(claim.id, "archive", claim.version)
    record_local(library)
    return {"claims": made, "versions": versions}


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def generate(scenario: str, root: Path, *, force: bool = False) -> dict[str, Any]:
    spec = SCENARIOS[scenario]
    root = root.resolve()
    _guard(root)
    marker = root / MARKER
    stamp = {"scenario": scenario, "seed": SEED, "version": VERSION}
    if marker.is_file() and json.loads(marker.read_text(encoding="utf-8")) == stamp and not force:
        return {"scenario": scenario, "root": str(root), "skipped": True}
    if (root / "data").exists():
        if not marker.is_file():
            raise SystemExit(f"refusing: {root / 'data'} exists and is not a fixture root (no {MARKER})")
        shutil.rmtree(root / "data")
    root.mkdir(parents=True, exist_ok=True)
    # An interrupted run leaves this partial stamp, so the next run rebuilds instead of refusing.
    marker.write_text(json.dumps({**stamp, "incomplete": True}), encoding="utf-8")
    os.environ["SAI_ROOT"] = str(root)
    os.environ["SAI_REQUIRE_ISOLATED_ROOT"] = "1"

    from sai.knowledge.ingestion.collection import CollectionService
    from sai.knowledge.ingestion.pipeline import default_staging_root
    from sai.knowledge.library import Library
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
    from sai.models import provider_settings
    from sai.paths import ensure_data_dirs
    from sai.runtime.conversation import ConversationStore
    from sai.runtime.personal_context import PersonalContextStore

    started = time.perf_counter()
    rng = random.Random(SEED)
    heavy = scenario == "heavy"
    ensure_data_dirs()
    # The provider shell: the settings file exists with no key and nothing enabled.
    provider_settings.ProviderSettingsStore(provider_settings.default_path(), workspace_id=WS).update_chain(
        order=[], fallback={})
    knowledge = WorkspaceKnowledgeStore(persist=True)
    conversations = ConversationStore(persist=True)
    library = Library(WS, root=knowledge.root, knowledge=knowledge, conversations=conversations,
                      staging_root=default_staging_root())
    collections = CollectionService(persist=True)
    collections.library = library
    stores = {"collections": collections, "library": library}

    shelves = _write_sources(rng, spec, heavy, stores) if spec["sources"] else {}
    source_ids = list(shelves)
    active = _activate(stores, source_ids, 10 if heavy else 2) if source_ids else 0
    # Last, because activating a source shelves it again under its computed domain.
    for sid, (domain, topic) in shelves.items():
        library.shelve(sid, by="sai", reason="fixture", domain=domain, topic=topic)
    topic_record = _write_topic_record(spec["claims"], library, shelves)
    if spec["concepts"]:
        _write_concepts(rng, spec["concepts"], source_ids)
    _write_threads(rng, spec["threads"], heavy, conversations, spec["unknowns"])
    _write_context(rng, spec["context"], PersonalContextStore(persist=True))
    world = _write_world(spec)

    marker.write_text(json.dumps(stamp), encoding="utf-8")
    data = root / "data"
    digest = hashlib.sha256()
    for f in sorted((data / "knowledge" / "staging").rglob("normalized.txt")):
        digest.update(f.read_bytes())
    return {"scenario": scenario, "root": str(root), "skipped": False, "sources": len(source_ids),
            "active_sources": active, "domains": spec["domains"], "concepts": spec["concepts"],
            "threads": spec["threads"], "context": spec["context"], "world": world, "unknowns": spec["unknowns"],
            **topic_record,
            "bytes": _size(data),
            "seconds": round(time.perf_counter() - started, 1), "text_sha256": digest.hexdigest()[:16]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--root", required=True, type=Path, help="an isolated folder; its data/ is replaced")
    parser.add_argument("--force", action="store_true", help="regenerate even when the root already holds this scenario")
    args = parser.parse_args()
    print(json.dumps(generate(args.scenario, args.root, force=args.force), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
