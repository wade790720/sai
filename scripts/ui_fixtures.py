"""Write one data volume (empty, 1m, 3m, 3y, 10y) into an isolated SAI_ROOT, for checking the UI.

    python scripts/ui_fixtures.py --scenario 3m  --root .sai-fixtures/3m
    python scripts/ui_fixtures.py --scenario 10y --root .sai-fixtures/10y --force

Everything goes through the real stores, so the files have the real format. No model is called and no key is written.
The same arguments and --as-of give the same files. A root that already holds the same scenario is left alone
unless --force; its dates stay where they were written, so --force also brings an old root up to today.
"""

from __future__ import annotations

import argparse
import datetime as datetime_module
import hashlib
import json
import os
import random
import shutil
import sys
import time
import types
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SEED = 300
VERSION = 7
MARKER = ".sai-ui-fixture"
WS = "workspace.local-default"

SCENARIOS: dict[str, dict[str, int]] = {
    "empty": dict(days=0, domains=0, sources=0, concepts=0, threads=0, context=0, unknowns=0, claims=0),
    "1m": dict(days=30, domains=3, sources=30, concepts=20, threads=40, context=10, unknowns=1, claims=8),
    "3m": dict(days=90, domains=8, sources=100, concepts=60, threads=150, context=30, unknowns=2, claims=25),
    "3y": dict(days=1095, domains=25, sources=1200, concepts=400, threads=1800, context=150, unknowns=3, claims=200),
    "10y": dict(days=3650, domains=60, sources=4000, concepts=1200, threads=6000, context=400, unknowns=3, claims=600),
}
#: The label a fixture writes where a consented model would. Named so nobody reads it as a real model's answer.
FIXTURE_MODEL = "fixture/no-model"
#: Sources 0 and 1 (on two topics) disagree on a figure; the local contradiction pass finds it, no model involved.
CONTRADICTION = ("老苔酵種每 12 小時餵一次", "老苔酵種每 24 小時餵一次")
LANGUAGE = "zh-TW"
BATCH = 100  # CollectionService saves its whole state per staged file, so one big collection is quadratic.
MAX_LETTERS = 120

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


_REAL_DATETIME = datetime
_REAL_UUID4 = uuid.uuid4


class _ClockMeta(type):
    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, _REAL_DATETIME)


class _Clock(_REAL_DATETIME, metaclass=_ClockMeta):
    moment: datetime = _REAL_DATETIME.now(timezone.utc)

    @classmethod
    def at(cls, moment: datetime) -> None:
        cls.moment = moment

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        cls.moment += timedelta(seconds=1)
        return cls.moment.astimezone(tz) if tz else cls.moment.astimezone().replace(tzinfo=None)

    @classmethod
    def utcnow(cls) -> datetime:
        return cls.now(timezone.utc).replace(tzinfo=None)


@contextmanager
def _moved_clock(seed: int) -> Iterator[None]:
    # The stores stamp rows from datetime.now() and name them from uuid4(), so history is written by moving those two.
    # Modules bound them at import, some under an alias, so the swap goes by value.
    ids = random.Random(seed)

    def seeded_uuid4() -> uuid.UUID:
        return uuid.UUID(int=ids.getrandbits(128), version=4)

    def swap(old_clock: Any, new_clock: Any, old_uuid: Any, new_uuid: Any) -> None:
        datetime_module.datetime, uuid.uuid4 = new_clock, new_uuid
        for name, module in list(sys.modules.items()):
            if name == "sai" or name.startswith("sai."):
                for attr, value in list(vars(module).items()):
                    if value is old_clock:
                        setattr(module, attr, new_clock)
                    elif value is old_uuid:
                        setattr(module, attr, new_uuid)

    swap(_REAL_DATETIME, _Clock, _REAL_UUID4, seeded_uuid4)
    try:
        yield
    finally:
        swap(_Clock, _REAL_DATETIME, seeded_uuid4, _REAL_UUID4)


def _spread(rng: random.Random, as_of: datetime, days: int, count: int) -> list[datetime]:
    if count == 1:
        return [as_of]
    moments = [as_of - timedelta(days=days * (count - 1 - i) / (count - 1)) for i in range(count)]
    return [m - timedelta(minutes=rng.randint(0, 180)) if m != as_of else m for m in moments]


def _title(rng: random.Random, i: int) -> str:
    pick = i % 10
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


def _body(rng: random.Random, i: int) -> str:
    sentences = [f"這是第 {i} 份來源的第 {n} 段，談到{rng.choice(_WORDS_ZH)}與{rng.choice(_WORDS_ZH)}。"
                 f" About {rng.choice(_WORDS_EN)} and {rng.choice(_WORDS_EN)}。{rng.choice(_WORDS_JA)}についてのメモ。"
                 for n in range(1 + (i % 4))]
    if i % 25 == 0:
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


def _domain_plan(total: int, domains: int) -> list[int]:
    """The domain index of each of `total` items, in time order. Earlier domains hold more and start sooner, so the
    star map shows circles of different sizes and ages. Every domain gets at least one item when there are enough."""
    if not domains:
        return []
    if total < domains:
        return [n % domains for n in range(total)]
    weights = [1 / (1 + d) ** 0.8 for d in range(domains)]
    spare = total - domains
    exact = [spare * w / sum(weights) for w in weights]
    counts = [1 + int(x) for x in exact]
    for d in sorted(range(domains), key=lambda d: exact[d] - int(exact[d]), reverse=True)[:total - sum(counts)]:
        counts[d] += 1
    slots = []
    for d, count in enumerate(counts):
        start = total * 0.7 * d / domains
        slots += [(start + (k + 0.5) * (total - start) / count, d) for k in range(count)]
    return [d for _, d in sorted(slots)]


def _write_sources(rng: random.Random, spec: dict[str, int], moments: list[datetime], stores: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Stage the sources; returns source id -> (domain, topic) to shelve."""
    from sai.knowledge.ingestion import collection as col_mod

    # Collection ids come from secrets; seed them so source ids repeat between runs.
    real_secrets = col_mod.secrets
    col_mod.secrets = types.SimpleNamespace(token_hex=lambda n: rng.randbytes(n).hex())
    try:
        return _stage_all(rng, spec, moments, stores)
    finally:
        col_mod.secrets = real_secrets


def _stage_all(rng: random.Random, spec: dict[str, int], moments: list[datetime], stores: dict[str, Any]) -> dict[str, tuple[str, str]]:
    service, library = stores["collections"], stores["library"]
    domains = _domain_names(spec["domains"])
    total = spec["sources"]
    shelves: dict[str, tuple[str, str]] = {}
    plan, seen = _domain_plan(total, len(domains)), [0] * len(domains)
    done = 0
    stage = service._stage

    # inventory() stages a whole batch at once; without this every file in it shares one date.
    def stage_at_its_moment(cid: str, n: int, path: str, *args: Any, **kwargs: Any) -> Any:
        _Clock.at(moments[int(Path(path).stem)])
        return stage(cid, n, path, *args, **kwargs)

    service._stage = stage_at_its_moment
    while done < total:
        count = min(BATCH, total - done)
        _Clock.at(moments[done])
        cid = service.create(WS, f"fixture-{done // BATCH:03d}")["id"]
        planned = []
        for k in range(count):
            i = done + k
            domain = domains[plan[i]]
            topic = f"主題{seen[plan[i]] % 5 + 1}"
            seen[plan[i]] += 1
            title = _title(rng, i)
            path = f"{domain}/{topic}/{i:05d}.html"
            _Clock.at(moments[i])
            service.add_file(cid, WS, path, _feed(_html(title, _body(rng, i))))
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


def _activate(stores: dict[str, Any], source_ids: list[str], moments: list[datetime], every: int) -> int:
    """Promote every n-th staged source, so the library shows both active and shelved sources."""
    from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
    from sai.knowledge.workspace_store import promote_bundle

    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    n = 0
    for sid, moment in zip(source_ids[::every], moments[::every]):
        _Clock.at(moment + timedelta(hours=2))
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


def _write_threads(rng: random.Random, moments: list[datetime], store: Any, unknowns: int) -> None:
    """Answers cite a source, except the first message pair of the first `unknowns` threads: those stay unanswered."""
    for t, moment in enumerate(moments):
        _Clock.at(moment)
        zh = rng.choice(_WORDS_ZH)
        title = f"關於{zh}的討論 {t}" if t % 7 else "很長的對話標題" * 15
        thread = store.create_thread(workspace_id=WS, title=title)
        for m in range(2 + t % 5):
            role = "user" if m % 2 == 0 else "assistant"
            text = f"第 {m} 句：{rng.choice(_WORDS_EN)} {zh} {rng.choice(_EMOJI)}。"
            unanswered = t < unknowns and m < 2
            if unanswered and role == "user":
                text = f"我該怎麼把{zh}做好？（第 {t} 題）"
            if t % 20 == 0 and role == "assistant":
                text += "很長的回答" * 600
            meta = {"citations": [{"source_id": "fixture"}]} if role == "assistant" and not unanswered else None
            store.append_message(thread_id=thread.id, workspace_id=WS, role=role, content=text, metadata=meta)


def _write_context(rng: random.Random, moments: list[datetime], store: Any) -> None:
    cats = ["PREFERENCE", "GOAL", "PROJECT", "VALUE", "CONSTRAINT", "INTEREST", "PROFILE", "LANGUAGE"]
    for n, moment in enumerate(moments):
        _Clock.at(moment)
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
    owners = _domain_plan(concepts, domains)
    for n in range(concepts):
        own = owners[n]
        placed = [own]
        if n % 4 == 0 and domains > 1:
            partner = (own + 1 + n // 4) % domains
            placed.append(partner if partner != own else (own + 1) % domains)
        plan.append(placed)
    return plan


def _write_world(spec: dict[str, int], as_of: datetime, rng: random.Random) -> dict[str, Any]:
    """Star-map domains, concepts and placements, through the stores the runtime writes them with."""
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
    from sai.cognition.universe import UniverseRef
    from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
    from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

    names = _domain_names(spec["domains"])
    plan = _world_plan(spec["concepts"], len(names)) if names else []
    moments = _spread(rng, as_of, spec["days"], len(plan))
    formed = {}
    for moment, placed in zip(moments, plan):
        for d in placed:
            formed.setdefault(d, moment)
    domain_store, placement_store = DomainCandidateStore(persist=True), DomainPlacementStore(persist=True)
    candidates = KnowledgeCandidateStore(persist=True)
    domain_ids = []
    for d, name in enumerate(names):
        _Clock.at(formed.get(d, as_of))
        domain_ids.append(domain_store.form_or_reinforce(
            workspace_id=WS, label=name, observation=DomainObservation(
                SupportKind.EXPLICIT_USER_NAMED, f"fixture:{name}", reason="fixture", explicit_user_named=True)).id)
    rng = random.Random(SEED + 1)
    placements: list[tuple[datetime, dict[str, Any]]] = []
    for n, (moment, placed) in enumerate(zip(moments, plan)):
        _Clock.at(moment)
        title = f"{rng.choice(_WORDS_ZH)}{rng.choice(_WORDS_EN)} {n}"
        concept = candidates.append(KnowledgeCandidate(
            id=f"cand_fixture{n:04d}", kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title=title,
            payload={"canonical_name": title}, provenance={"origin": "USER_STATEMENT", "source_refs": []}))
        for d in placed:
            placement_store.record_or_reinforce(
                workspace_id=WS, knowledge_ref=concept.id, domain_ref=domain_ids[d],
                observation=PlacementObservation(SupportKind.EXPLICIT_USER_NAMED, f"fixture:{n}:{d}", reason="fixture",
                                                 explicit=True))
            placements.append((moment, {"domain_ref": domain_ids[d], "knowledge_ref": concept.id, "support_refs": [f"fixture:{n}:{d}"]}))
    relations = _write_relations(candidates, plan, moments)
    links = {tuple(sorted(p)) for p in plan if len(p) > 1}
    return {"domains": [(formed.get(d, as_of), domain_ids[d]) for d in range(len(names))], "placement_rows": placements,
            "counts": {"world_domains": len(names), "placements": sum(len(p) for p in plan), "links": len(links), **relations}}


def _write_relations(candidates: Any, plan: list[list[int]], moments: list[datetime]) -> dict[str, int]:
    """RELATION candidates between the fixture concepts, as growth writes them: HYPOTHESIZED, still undecided.
    Every 3rd concept links to one half the list away, which often sits in another region; every 4th link is confirmed."""
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, approve_candidate
    from sai.cognition.universe import UniverseRef
    from sai.knowledge.models import Relation, RelationType

    kinds = [RelationType.SUPPORTS, RelationType.RELATED_TO, RelationType.APPLIES_TO, RelationType.CONTRADICTS]
    total = cross = confirmed = 0
    for n in range(0, len(plan), 3):
        target = (n + len(plan) // 2 + 1) % len(plan)
        if target == n:
            continue
        _Clock.at(max(moments[n], moments[target]))
        kind = kinds[total % len(kinds)]
        source, dest = f"cand_fixture{n:04d}", f"cand_fixture{target:04d}"
        relation = Relation(id=f"relation.fixture.{n:04d}", source_ref=source, target_ref=dest, relation_type=kind,
                            status="HYPOTHESIZED", notes=f"測試連結 {n}：兩個概念在同一份來源一起出現。")
        row = candidates.append(KnowledgeCandidate(
            id=f"cand_fixture_rel{n:04d}", kind=CandidateKind.RELATION, owner=UniverseRef.for_workspace(WS),
            title=f"{source} {kind.value} {dest}", payload=relation.model_dump(mode="json"),
            provenance={"origin": "USER_STATEMENT", "source_refs": []}))
        if total % 4 == 3:
            approve_candidate(candidates, row.id, approved_by="fixture")
            confirmed += 1
        total += 1
        cross += not set(plan[n]) & set(plan[target])  # the star map's rule: the two ends share no region
    return {"relations": total, "cross_region_relations": cross, "confirmed_relations": confirmed}


def _region_ids(world: dict[str, Any]) -> dict[str, str]:
    """Region name -> its id, for the fixture regions."""
    return {name: dom_id for name, (_when, dom_id) in zip(_domain_names(len(world["domains"])), world["domains"])}


def _place_sources(world: dict[str, Any], shelves: dict[str, tuple[str, str]], moments: list[datetime]) -> None:
    """Each source gets one placement in the region its folder is named after, as region formation writes it.
    The Library derives its region from that placement; nothing is copied onto the library row."""
    from sai.runtime.domain_candidate import SupportKind
    from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

    ids = _region_ids(world)
    store = DomainPlacementStore(persist=True)
    for moment, (sid, (domain, _topic)) in zip(moments, shelves.items()):
        _Clock.at(moment + timedelta(hours=3))
        store.record_or_reinforce(workspace_id=WS, knowledge_ref=sid, domain_ref=ids[domain], observation=PlacementObservation(
            SupportKind.SOURCE_GROUNDED_SIGNAL, f"fixture:source:{sid}", reason="fixture"))


def _write_refined(library: Any, source_ids: list[str], moments: list[datetime]) -> dict[str, int]:
    """A refined document for every 3rd active source, in the refine store's own row format, labelled FIXTURE_MODEL.
    Every 5th one names an older content hash, so it reads as out of date (過時)."""
    from sai.runtime import refine

    made = stale = 0
    active = [(sid, moment) for sid, moment in zip(source_ids, moments) if library.content_hash(sid)]
    for i, (sid, moment) in enumerate(active[::3]):
        _Clock.at(moment + timedelta(hours=6))
        old = made % 5 == 4
        content_hash = "fixture-older-text" if old else library.content_hash(sid)
        result = {
            "v": 2, "id": refine._new_id(sid, content_hash), "sources": [{"id": sid, "content_hash": content_hash}],
            "source_id": sid, "content_hash": content_hash, "pipeline": refine.PIPELINE_VERSION, "provider": None,
            "model": FIXTURE_MODEL, "chain": [FIXTURE_MODEL], "at": refine._now(), "status": "SUCCEEDED", "ok": True,
            "error": None, "partial": False, "windows_failed": [],
            "mode": "rebuild", "key_points": [],
            "body": {"sections": [{"heading": None, "blocks": [
                {"kind": "paragraph", "text": f"測試提煉稿 {i}：這份來源的重點。", "citations": [], "label": "ok"}]}]},
            "editor_notes": {"status": "empty"}, "references": [], "omitted": [], "counts": {"sections": 1, "units": 1}, "calls": [],
        }
        refine._append(library, {"type": "result", "source_id": sid, "content_hash": content_hash,
                                 "pipeline": refine.PIPELINE_VERSION, "provider": None, "at": result["at"], "result": result})
        made += 1
        stale += old
    return {"refined": made, "refined_stale": stale}


def _write_snapshots(days: int, as_of: datetime, library: Any, world: dict[str, Any]) -> int:
    from sai.runtime import versions

    if not days or not world["domains"]:
        return 0
    graph = {"domains": [], "placements": []}
    core = types.SimpleNamespace(library=library, workspace_id=WS, world_graph=types.SimpleNamespace(build=lambda: graph))
    # The duplicate check re-reads the whole file per call, and this loop writes each day once.
    read_rows, versions._rows = versions._rows, lambda _path: []
    try:
        for back in range(days, -1, -1):
            day = as_of - timedelta(days=back)
            graph["domains"] = [{"id": rid} for when, rid in world["domains"] if when <= day]
            graph["placements"] = [row for when, row in world["placement_rows"] if when <= day]
            _Clock.at(day)
            versions.ensure_today_snapshot(core)
    finally:
        versions._rows = read_rows
    return days + 1


def _write_letters(rng: random.Random, days: int, as_of: datetime) -> int:
    from sai.changes import ChangeLogStore
    from sai.runtime.letter import WRITTEN, today_letter

    if not days or not ChangeLogStore().query(tenant_id=WS)["changes"]:
        return 0

    def writer(_system: str, prompt: str) -> tuple[str, str, dict[str, Any]]:
        ref = next(line for line in prompt.splitlines() if line.startswith("- chg_")).split()[1]
        body = {"paragraphs": [[{"text": f"這段時間多了和{rng.choice(_WORDS_ZH)}有關的內容。", "refs": [ref]}]],
                "insight": None, "questions": []}
        return json.dumps(body, ensure_ascii=False), "", {"provider": "fixture", "model": FIXTURE_MODEL}

    offset = int(as_of.astimezone().utcoffset().total_seconds() // 60)
    written = 0
    step = max(1, days // MAX_LETTERS)
    for back in sorted(range(0, days + 1, step), reverse=True):
        row = today_letter(tenant_id=WS, offset_minutes=offset, writer=writer, context=[],
                           tally=lambda _s, _u: {"contradictions": 0, "background_jobs": 0}, now=as_of - timedelta(days=back))
        written += row["status"] == WRITTEN
    return written


def _write_topic_record(count: int, library: Any, shelves: dict[str, tuple[str, str]], moments: list[datetime],
                        region_ids: dict[str, str]) -> dict[str, int]:
    """Summary versions and claims on the region of the first source, through the real stores. Claim n takes the n % 6-th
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
    texts = ["這個區域的來源談到學習與習慣。", "這個區域的來源談到學習、習慣與閱讀，第二次萃取多了閱讀。",
             "這個區域的來源談到學習、習慣與閱讀。新加入的來源補上寫作。", "四份來源都談到學習與習慣；閱讀與寫作各有一份。"]
    whys = ["first", "membership_changed", "source_changed", "regenerated"]
    versions = 0
    version_count = 2 if count < 10 else 4
    for n in range(version_count):
        _Clock.at(moments[n * (len(moments) - 1) // (version_count - 1)])
        versions += add_version(core, f"region:{region_ids[first[0]]}", texts[n], whys[n], same, LANGUAGE) is not None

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
        _Clock.at(moments[made])
        page = library.page(sid) or {}
        made += store.propose(text, [EvidenceRef(source_id=sid, quote=text, independence_key=sid, context=text + "。",
                                                 source_rev=page.get("content_hash"), origin="essence")],
                              [{"label": "SUPPORTED", "basis": "fixture"}]) is not None
    for n in range(count - made):
        _Clock.at(moments[made])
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


def generate(scenario: str, root: Path, *, force: bool = False, as_of: datetime | None = None) -> dict[str, Any]:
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
    # Loads every store now, so no class is built while the stand-in datetime is in place.
    import sai.runtime.core  # noqa: F401

    with _moved_clock(SEED + 2):
        return _generate(scenario, root, spec, stamp, marker, as_of or _REAL_DATETIME.now(timezone.utc))


def _generate(scenario: str, root: Path, spec: dict[str, int], stamp: dict[str, Any], marker: Path, as_of: datetime) -> dict[str, Any]:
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
    days = spec["days"]
    times = random.Random(SEED + 3)
    _Clock.at(as_of - timedelta(days=days))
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

    source_times = _spread(times, as_of, days, spec["sources"])
    shelves = _write_sources(rng, spec, source_times, stores) if spec["sources"] else {}
    source_ids = list(shelves)
    active = _activate(stores, source_ids, source_times, 2 if spec["sources"] <= 100 else 10) if source_ids else 0
    claim_moments = _spread(times, as_of, days, spec["claims"])
    if spec["concepts"]:
        _write_concepts(rng, spec["concepts"], source_ids)
    _write_threads(rng, _spread(times, as_of, days, spec["threads"]), conversations, spec["unknowns"])
    _write_context(rng, _spread(times, as_of, days, spec["context"]), PersonalContextStore(persist=True))
    world = _write_world(spec, as_of, times)
    _place_sources(world, shelves, source_times)
    topic_record = _write_topic_record(spec["claims"], library, shelves, claim_moments, _region_ids(world))
    refined = _write_refined(library, source_ids, source_times) if source_ids else {"refined": 0, "refined_stale": 0}
    snapshots = _write_snapshots(days, as_of, library, world)
    letters = _write_letters(times, days, as_of)

    marker.write_text(json.dumps(stamp), encoding="utf-8")
    data = root / "data"
    digest = hashlib.sha256()
    for f in sorted((data / "knowledge" / "staging").rglob("normalized.txt")):
        digest.update(f.read_bytes())
    return {"scenario": scenario, "root": str(root), "skipped": False, "sources": len(source_ids),
            "active_sources": active, "domains": spec["domains"], "concepts": spec["concepts"],
            "threads": spec["threads"], "context": spec["context"], "world": world["counts"], "unknowns": spec["unknowns"],
            **topic_record, **refined, "snapshots": snapshots, "letters": letters,
            "bytes": _size(data),
            "seconds": round(time.perf_counter() - started, 1), "text_sha256": digest.hexdigest()[:16]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    parser.add_argument("--root", required=True, type=Path, help="an isolated folder; its data/ is replaced")
    parser.add_argument("--force", action="store_true", help="regenerate even when the root already holds this scenario")
    parser.add_argument("--as-of", type=datetime.fromisoformat, help="the day the span ends (ISO, with an offset); default is now")
    args = parser.parse_args()
    print(json.dumps(generate(args.scenario, args.root, force=args.force, as_of=args.as_of), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
