"""KNOWLEDGE-LIBRARY-001 — shelves stay within three levels, and an owner shelf stays."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.jsonl_store import append_jsonl_line
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation
from tests.test_runtime_settings_002 import _post

WS = "workspace.local-default"


def _html(title: str, body: str, *, image: bool = False) -> bytes:
    tag = "<img src='figs/a.jpg' alt='附圖'>" if image else ""
    return (
        f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p>{tag}</body></html>"
    ).encode("utf-8")


def _feed(data: bytes):
    def stream(sink):
        sink(data)
        return len(data)

    return stream


def _rows(library: Library) -> list[dict]:
    if not library.file.exists():
        return []
    return [json.loads(line) for line in library.file.read_text(encoding="utf-8").splitlines() if line.strip()]


def _stage(tmp_path: Path) -> tuple[Library, CollectionService, str, dict]:
    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    collection_id = service.create(WS, "圖書館")["id"]
    body = ("填充" * 250) + "獨特全文標記"
    files = {
        "outer/課/週/章/note.html": _html("章節筆記", body, image=True),
        "outer/loose.html": _html("單獨檔案", "沒有資料夾"),
    }
    for path, data in files.items():
        service.add_file(collection_id, WS, path, _feed(data))
    view = service.inventory(collection_id, WS)
    staged = {item["path"]: item for item in view["items"] if item["status"] == "STAGED"}
    return library, service, collection_id, staged


def _source(source_id: str, title: str, kind: SourceKind = SourceKind.ARTICLE, **kwargs) -> Source:
    return Source(id=source_id, source_kind=kind, title=title, **kwargs)


def _observation(ref: str) -> DomainObservation:
    return DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=ref, explicit_user_named=True,
    )


def _placement(ref: str) -> PlacementObservation:
    return PlacementObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=ref, reason="named", explicit=True,
    )


def test_three_levels_tree_counts_and_search(tmp_path: Path):
    library, _service, _cid, staged = _stage(tmp_path)
    tree = library.tree()
    assert [set(topic) for domain in tree["domains"] for topic in domain["topics"]] == [{"topic", "count", "code", "topic_id"}] * 2
    domain = tree["domains"][0]
    assert domain["domain"] == "未分類"
    assert domain["count"] == 2
    assert {item["topic"]: item["count"] for item in domain["topics"]} == {"課/週/章": 1, "outer": 1}  # LIBRARY-REORG-001 item 7: the dropped folder, not 檔案
    assert all("topics" not in item and "children" not in item for item in domain["topics"])

    by_title = library.list_sources(q="章節筆記")
    by_body = library.list_sources(q="獨特全文標記")
    assert len(by_title) == 1 and len(by_body) == 1
    assert by_title[0]["id"] == by_body[0]["id"]
    assert by_title[0]["title"] == "章節筆記"
    assert library.list_sources(q="沒有這句") == []

    detail = library.page(by_body[0]["id"])
    assert detail is not None
    assert len(detail["summary"]) <= 400
    assert "獨特全文標記" not in detail["summary"]
    assert detail["original"]["uri"] is None
    assert detail["original"]["location"] == "LOCAL_FILE"
    assert detail["active"] is False
    assert detail["figures"][0]["alt"] == "附圖"
    assert detail["topic"] == "課/週/章"
    loose = next(item for path, item in staged.items() if path.endswith("loose.html"))
    assert library.page(f"source.ingest.{loose['run_id']}")["topic"] == "outer"  # the dropped folder (REORG item 7)


def test_owner_shelf_survives_sai_and_a_later_sai_row(tmp_path: Path):
    library, _service, _cid, staged = _stage(tmp_path)
    item = staged["課/週/章/note.html"]
    source_id = f"source.ingest.{item['run_id']}"
    moved = library.reshelve(source_id, domain="自訂領域", topic="自訂主題")
    assert moved is not None and moved["by"] == "owner"
    owned = [row for row in _rows(library) if row["source_id"] == source_id]

    library.on_staged(type("Run", (), {"artifact_dir": str(library.staging_root / item["run_id"])})(), workspace_id=WS)
    assert [row for row in _rows(library) if row["source_id"] == source_id] == owned
    assert library.page(source_id)["domain"] == "自訂領域"
    assert library.page(source_id)["topic"] == "自訂主題"

    append_jsonl_line(library.file, json.dumps({
        "source_id": source_id, "domain": "被蓋掉", "topic": "被蓋掉", "by": "sai",
        "at": "2026-10-26T00:00:00+00:00", "reason": "late",
    }, ensure_ascii=False))
    assert library.page(source_id)["domain"] == "自訂領域"
    assert library.page(source_id)["by"] == "owner"
    assert library.tree()["domains"][0]["domain"] == "自訂領域"


def test_kind_topics_and_web_link(tmp_path: Path):
    library = Library(WS, root=tmp_path / "knowledge")
    web = _source("source.ingest.web", "Pricing Guide", SourceKind.WEBSITE, uri="https://example.com/a")
    video = _source("source.ingest.vid", "片", SourceKind.VIDEO)
    local = _source("source.ingest.file", "檔", SourceKind.OTHER, uri="C:/tmp/a.txt")
    assert library.shelve(web)["topic"] == "網址"
    assert library.shelve(video)["topic"] == "影片"
    assert library.shelve(local)["topic"] == "檔案"
    assert library.list_sources(q="pricing")[0]["id"] == web.id
    assert library.page(web.id)["original"] == {"uri": "https://example.com/a", "location": "WEB"}
    assert library.page(local.id)["original"] == {"uri": None, "location": "LOCAL_FILE"}


def test_domain_placement_concept_and_citations(tmp_path: Path):
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    candidates = KnowledgeCandidateStore(persist=False)
    conversations = ConversationStore(persist=False)
    library = Library(
        WS, root=tmp_path / "knowledge", placements=placements, domains=domains,
        candidates=candidates, conversations=conversations,
    )
    domain = domains.form_or_reinforce(workspace_id=WS, label="定價", observation=_observation("obs-1"))
    assert domain is not None
    domains.set_display_name(domain.id, name="定價學")
    direct = _source("source.ingest.direct", "直接放")
    placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref=direct.id, domain_ref=domain.id, observation=_placement("obs-1"),
    )
    assert library.shelve(direct)["domain"] == "定價學"
    assert not str(library.page(direct.id)["domain"]).startswith("dom_")

    via = _source("source.ingest.via", "經概念")
    concept = candidates.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="定價概念", source_refs=[via.id],
    ))
    candidates.append(KnowledgeCandidate(
        kind=CandidateKind.EVIDENCE, owner=UniverseRef.for_workspace(WS), title="一則證據", source_refs=[via.id],
    ))
    placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref=concept.id, domain_ref=domain.id, observation=_placement("obs-2"),
    )
    assert library.shelve(via)["domain"] == "定價學"
    detail = library.page(via.id)
    assert [item["title"] for item in detail["concepts"]] == ["定價概念"]
    assert [item["title"] for item in detail["candidates"]] == ["一則證據"]
    # Owner 2026-10-28: a relation shows as two readable names and a type.
    candidates.append(KnowledgeCandidate(
        kind=CandidateKind.RELATION, owner=UniverseRef.for_workspace(WS), source_refs=[via.id],
        title="concept.三步驟週期 RELATED_TO concept.漏斗",
        payload={"source_ref": "concept.三步驟週期", "target_ref": concept.id, "relation_type": "RELATED_TO"},
    ))
    rel = [item for item in library.page(via.id)["candidates"] if "relation" in item]
    assert rel[0]["relation"] == {"from": "三步驟週期", "to": "定價概念", "type": "RELATED_TO"}

    domains.reject(domain.id, reason="不再使用")
    rejected = _source("source.ingest.rejected", "被拒")
    placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref=rejected.id, domain_ref=domain.id, observation=_placement("obs-3"),
    )
    assert library.shelve(rejected)["domain"] == "未分類"

    conversations.append_message(
        thread_id="t", role="user", content="問", workspace_id=WS,
        metadata={"citations": [{"source_id": via.id}]},
    )
    conversations.append_message(
        thread_id="t", role="assistant", content="答", workspace_id=WS,
        metadata={
            "citations": [{"source_id": via.id}, {"source_ref": via.id}],
            "post_turn_basis": [{"source_id": via.id}],
        },
    )
    conversations.append_message(
        thread_id="t", role="assistant", content="別的", workspace_id=WS,
        metadata={"post_turn_basis": [{"source_id": "source.ingest.other"}]},
    )
    assert library.citation_count(via.id) == 1
    assert library.page(via.id)["citation_count"] == 1


def test_the_source_list_reads_each_shelf_file_once(tmp_path: Path, monkeypatch):
    import sai.knowledge.library as library_module
    import sai.knowledge.library_reorg as reorg_module

    library, _service, _cid, staged = _stage(tmp_path)
    library.conversations = ConversationStore(persist=False)
    note = f"source.ingest.{staged['課/週/章/note.html']['run_id']}"
    loose = f"source.ingest.{next(item for path, item in staged.items() if path.endswith('loose.html'))['run_id']}"
    library.reshelve(note, domain="自訂領域", topic="自訂主題")
    library.rename(loose, "新名字")
    library.conversations.append_message(
        thread_id="t", role="assistant", content="答", workspace_id=WS,
        metadata={"citations": [{"source_id": note}], "post_turn_basis": [{"source_ref": note}]},
    )
    library.list_sources()  # the document index is cached per shelf state; this request builds it

    reads: dict[str, int] = {}
    real = library_module.read_jsonl_safe

    def counting(path):
        reads[Path(path).name] = reads.get(Path(path).name, 0) + 1
        return real(path)

    monkeypatch.setattr(library_module, "read_jsonl_safe", counting)
    monkeypatch.setattr(reorg_module, "read_jsonl_safe", counting)
    items = {item["id"]: item for item in library.list_sources()}

    assert reads == {"shelves.jsonl": 1, "codes.jsonl": 1, "order.jsonl": 1}
    assert items[note]["code"] is not None and items[note]["code"] == library.code(note)
    assert items[loose]["title"] == "新名字"
    assert (items[note]["citation_count"], items[loose]["citation_count"]) == (1, 0)


def test_other_workspace_cannot_see_the_shelf_or_the_text(tmp_path: Path):
    staging = tmp_path / "staging"
    root = tmp_path / "knowledge"
    run_id = "run-a"
    art = staging / run_id
    art.mkdir(parents=True)
    source_id = f"source.ingest.{run_id}"
    (art / "normalized.txt").write_text("秘密全文只有 A 看得到", encoding="utf-8")
    (art / "staged_bundle.yaml").write_text(yaml.safe_dump({
        "sources": [{
            "id": source_id,
            "type": "SOURCE",
            "source_kind": "ARTICLE",
            "title": "只在 A",
            "notes": "requested_destination=workspace:workspace.a; segments=1",
        }],
    }, allow_unicode=True), encoding="utf-8")
    (art / "manifest.json").write_text(json.dumps({
        "requested_destination_scope": {"kind": "workspace", "id": "workspace.a"},
    }), encoding="utf-8")
    owner = Library("workspace.a", root=root, staging_root=staging)
    other = Library("workspace.b", root=root, staging_root=staging)
    home = Library(WS, root=root, staging_root=staging)
    assert owner.on_staged(type("Run", (), {"artifact_dir": str(art)})(), workspace_id="workspace.a")["topic"]
    assert "秘密全文" in owner.page(source_id)["summary"]
    assert other.page(source_id) is None
    assert home.page(source_id) is None
    assert other.list_sources(q="秘密") == []
    assert home.list_sources(q="只在 A") == []
    assert other.reshelve(source_id, domain="領域", topic="主題") is None
    assert other.tree() == {"domains": []}
    assert _rows(other) == []


def _staged_source(art: Path, source_id: str, title: str) -> None:
    art.mkdir(parents=True)
    (art / "normalized.txt").write_text(f"{title}的全文", encoding="utf-8")
    (art / "staged_bundle.yaml").write_text(yaml.safe_dump({
        "sources": [{"id": source_id, "type": "SOURCE", "source_kind": "ARTICLE", "title": title}],
    }, allow_unicode=True), encoding="utf-8")


def test_unstamped_staging_belongs_only_to_the_default_workspace(tmp_path: Path):
    staging = tmp_path / "staging"
    root = tmp_path / "knowledge"
    open_id = "source.ingest.run-open"
    _staged_source(staging / "run-open", open_id, "沒戳記")
    pack_id = "source.ingest.run-pack"
    pack = staging / "run-pack"
    _staged_source(pack, pack_id, "知識包")
    (pack / "manifest.json").write_text(json.dumps({
        "requested_destination_scope": {"kind": "knowledge_pack", "id": "pack.example"},
    }), encoding="utf-8")
    home = Library(WS, root=root, staging_root=staging)
    other = Library("workspace.other", root=root, staging_root=staging)
    assert "沒戳記的全文" in home.page(open_id)["summary"]
    assert "知識包的全文" in home.page(pack_id)["summary"]
    assert other.page(open_id) is None
    assert other.page(pack_id) is None
    assert other.reshelve(open_id, domain="領域", topic="主題") is None
    assert _rows(other) == []


def test_figure_sources_and_foreign_domains_stay_inside(tmp_path: Path):
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    library = Library(WS, root=tmp_path / "knowledge", placements=placements, domains=domains)
    marked = _source("source.ingest.figs", "圖", metadata={"figures": [
        {"src": "file:///C:/secret.png", "path": "課/a.jpg", "alt": "好"},
        {"src": "https://cdn.example/a.png", "path": "C:/Users/secret.png", "alt": "網"},
    ]})
    library.shelve(marked)
    figures = library.page(marked.id)["figures"]
    assert figures[0]["src"] is None and figures[0]["path"] == "課/a.jpg" and figures[0]["alt"] == "好"
    assert figures[1]["src"] == "https://cdn.example/a.png" and figures[1]["path"] is None

    foreign = domains.form_or_reinforce(
        workspace_id="workspace.other", label="別人的領域", observation=_observation("obs-foreign"),
    )
    outsider = _source("source.ingest.outsider", "別領域")
    placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref=outsider.id, domain_ref=foreign.id, observation=_placement("obs-foreign"),
    )
    assert library.shelve(outsider)["domain"] == "未分類"


def test_shelf_failure_does_not_fail_stage_or_activate(tmp_path: Path):
    class Boom:
        def on_staged(self, *_args, **_kwargs):
            raise RuntimeError("shelf disk")

        def on_promoted(self, _bundle):
            raise RuntimeError("shelf disk")

    service = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    service.library = Boom()
    collection_id = service.create(WS, "庫")["id"]
    service.add_file(collection_id, WS, "note.html", _feed(_html("標題", "正文")))
    view = service.inventory(collection_id, WS)
    assert view["status"] == "INVENTORIED"
    assert any(item["status"] == "STAGED" for item in view["items"])

    from sai.runtime.server import _shelve_activated

    class _Core:
        library = Boom()

    _shelve_activated(_Core(), object())


def _get(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_http_routes_promote_and_foreign_id(monkeypatch, tmp_path: Path):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    collection = core.collections.create(WS, "庫")
    body = ("填充" * 80) + "獨特全文標記"
    core.collections.add_file(
        collection["id"], WS, "outer/課/週/章/note.html", _feed(_html("章節筆記", body, image=True)),
    )
    view = core.collections.inventory(collection["id"], WS)
    item = next(row for row in view["items"] if row["status"] == "STAGED")
    source_id = f"source.ingest.{item['run_id']}"

    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, tree = _get(f"{base}/v1/library")
        assert status == 200
        assert tree["domains"][0]["topics"] == [{"topic": "課/週/章", "count": 1, "code": None, "topic_id": None}]
        status, found = _get(f"{base}/v1/library/sources?q={urllib.parse.quote('獨特全文標記')}")
        assert status == 200 and found["count"] == 1 and found["sources"][0]["title"] == "章節筆記"
        status, titled = _get(f"{base}/v1/library/sources?q={urllib.parse.quote('章節筆記')}")
        assert titled["count"] == 1

        domain = core.domain_candidates.form_or_reinforce(
            workspace_id=WS, label="定價", observation=_observation("http-1"),
        )
        core.domain_candidates.set_display_name(domain.id, name="定價學")
        core.domain_placements.record_or_reinforce(
            workspace_id=WS, knowledge_ref=source_id, domain_ref=domain.id, observation=_placement("http-1"),
        )
        status, activated = _post(f"{base}/v1/knowledge/{item['run_id']}/activate", {})
        assert status == 200 and activated["ok"] is True
        status, detail = _get(f"{base}/v1/library/sources/{source_id}")
        assert status == 200
        assert detail["source"]["domain"] == "定價學"
        assert detail["source"]["active"] is True
        assert detail["source"]["original"]["uri"] is None
        status, still = _get(f"{base}/v1/library/sources?q={urllib.parse.quote('獨特全文標記')}")
        assert status == 200 and still["count"] == 1
        reasons = [row["reason"] for row in _rows(core.library) if row["source_id"] == source_id]
        assert reasons == ["intake", "promote"]

        status, missing = _post(f"{base}/v1/library/sources/{source_id}/shelf", {"domain": "", "topic": "架"})
        assert status == 400 and missing["error"] == "domain_required"
        status, moved = _post(f"{base}/v1/library/sources/{source_id}/shelf", {"domain": "主人", "topic": "架"})
        assert status == 200 and moved["shelf"]["by"] == "owner"
        before = [row for row in _rows(core.library) if row["source_id"] == source_id]
        core.library.on_promoted(core.knowledge.list_bundles(scope_id=WS)[-1])
        assert [row for row in _rows(core.library) if row["source_id"] == source_id] == before

        status, unknown = _get(f"{base}/v1/library/sources/source.ingest.missing")
        assert status == 404 and unknown == {"ok": False, "error": "not_found"}

        other = Library(
            "workspace.other", root=core.library.root, knowledge=core.knowledge,
            staging_root=core.library.staging_root,
        )

        class _Foreign:
            library = other

        monkeypatch.setattr(srv, "_CORE", _Foreign())
        status, hidden = _get(f"{base}/v1/library/sources/{source_id}")
        assert status == 404 and hidden == {"ok": False, "error": "not_found"}
        assert WS not in json.dumps(hidden)
        status, _abroad = _post(
            f"{base}/v1/library/sources/{source_id}/shelf", {"domain": "別人", "topic": "架"},
        )
        assert status == 404
        assert _rows(other) == []
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_inventory_after_an_interruption_stages_each_file_once(monkeypatch, tmp_path: Path):
    """AUDIT-004: a re-run reuses the folders a killed inventory staged and clears a half-written one."""
    from sai.knowledge.ingestion import collection as collection_module

    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    collection_id = service.create(WS, "中斷")["id"]
    for i in range(5):
        service.add_file(collection_id, WS, f"drop/n{i}.html", _feed(_html(f"第{i}篇", f"內容{i}" * 40)))

    real = collection_module.run_ingestion
    calls = []

    def killed_at_three(request, **kwargs):
        if len(calls) == 3:
            (staging / request.run_id).mkdir(parents=True)  # the killed file left a half-written folder
            (staging / request.run_id / "normalized.txt").write_text("half", encoding="utf-8")
            raise KeyboardInterrupt
        calls.append(request.run_id)
        return real(request, **kwargs)

    monkeypatch.setattr(collection_module, "run_ingestion", killed_at_three)
    with pytest.raises(KeyboardInterrupt):
        service.inventory(collection_id, WS)
    monkeypatch.setattr(collection_module, "run_ingestion", real)

    view = service.inventory(collection_id, WS)
    statuses = [item["status"] for item in view["items"]]
    assert statuses == ["STAGED"] * 5
    run_ids = [item["run_id"] for item in view["items"]]
    assert len(set(run_ids)) == 5
    assert sorted(p.name for p in staging.iterdir()) == sorted(run_ids)
    shelved = [row["source_id"] for row in _rows(library)]
    assert len(shelved) == len(set(shelved)) == 5


def _interrupted(monkeypatch, tmp_path: Path, names: list[tuple[str, str]], kill_after: int):
    """AUDIT-004: drop the files, then kill the inventory after kill_after files are staged."""
    from sai.knowledge.ingestion import collection as collection_module

    staging = tmp_path / "staging"
    library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    collection_id = service.create(WS, "中斷")["id"]
    for name, body in names:
        service.add_file(collection_id, WS, f"drop/{name}.html", _feed(_html(name, body * 40)))
    real = collection_module.run_ingestion
    calls = []

    def killed(request, **kwargs):
        if len(calls) == kill_after:
            raise KeyboardInterrupt
        calls.append(request.run_id)
        return real(request, **kwargs)

    monkeypatch.setattr(collection_module, "run_ingestion", killed)
    with pytest.raises(KeyboardInterrupt):
        service.inventory(collection_id, WS)
    monkeypatch.setattr(collection_module, "run_ingestion", real)
    return staging, library, service, collection_id


def _staged_text(staging: Path, item: dict) -> str:
    return (staging / item["run_id"] / "normalized.txt").read_text(encoding="utf-8")


def test_inventory_does_not_reuse_another_files_staged_folder(monkeypatch, tmp_path: Path):
    """AUDIT-004: a file added after a kill shifts the run_ids; no item takes another file's text."""
    staging, _library, service, collection_id = _interrupted(
        monkeypatch, tmp_path, [("b", "乙"), ("c", "丙"), ("d", "丁")], kill_after=2)
    assert service.get(collection_id, WS)["status"] == "OPEN"
    service.add_file(collection_id, WS, "drop/a.html", _feed(_html("a", "甲" * 40)))
    view = service.inventory(collection_id, WS)
    texts = {item["path"]: _staged_text(staging, item) for item in view["items"]}
    assert ["甲" in texts["a.html"], "乙" in texts["b.html"], "丙" in texts["c.html"], "丁" in texts["d.html"]] \
        == [True] * 4


def test_inventory_saves_the_state_after_each_staged_file(monkeypatch, tmp_path: Path):
    """AUDIT-004: a kill loses at most the file in progress."""
    _staging, _library, service, collection_id = _interrupted(
        monkeypatch, tmp_path, [(f"n{i}", f"內容{i}") for i in range(4)], kill_after=2)
    saved = service.get(collection_id, WS)
    assert saved["status"] == "OPEN"
    assert [(item["path"], item["status"]) for item in saved["items"]] == [("n0.html", "STAGED"), ("n1.html", "STAGED")]


def test_inventory_stages_again_when_the_staged_text_is_missing(monkeypatch, tmp_path: Path):
    """AUDIT-004: a STAGED manifest without normalized.txt is not reusable."""
    staging, _library, service, collection_id = _interrupted(
        monkeypatch, tmp_path, [(f"n{i}", f"內容{i}") for i in range(3)], kill_after=2)
    (staging / f"{collection_id}-0000" / "normalized.txt").unlink()
    view = service.inventory(collection_id, WS)
    assert [item["status"] for item in view["items"]] == ["STAGED"] * 3
    assert "內容0" in _staged_text(staging, view["items"][0])


def test_inventory_reuses_staged_folders_after_the_staging_root_moves(monkeypatch, tmp_path: Path):
    """AUDIT-004: a reused folder is read where it is now, not at the path its manifest recorded."""
    staging, library, _service, collection_id = _interrupted(
        monkeypatch, tmp_path, [(f"n{i}", f"內容{i}") for i in range(3)], kill_after=2)
    moved = tmp_path / "moved"
    staging.rename(moved)
    service = CollectionService(root=tmp_path / "col", staging_root=moved)
    service.library = library
    view = service.inventory(collection_id, WS)
    assert [item["status"] for item in view["items"]] == ["STAGED"] * 3
    assert all(f"內容{i}" in _staged_text(moved, item) for i, item in enumerate(view["items"]))


def _kill_inventory(monkeypatch, service: CollectionService, collection_id: str, kill_after: int) -> None:
    from sai.knowledge.ingestion import collection as collection_module

    real = collection_module.run_ingestion
    calls = []

    def killed(request, **kwargs):
        if len(calls) == kill_after:
            raise KeyboardInterrupt
        calls.append(request.run_id)
        return real(request, **kwargs)

    monkeypatch.setattr(collection_module, "run_ingestion", killed)
    with pytest.raises(KeyboardInterrupt):
        service.inventory(collection_id, WS)
    monkeypatch.setattr(collection_module, "run_ingestion", real)


def _bundle_keys(staging: Path, item: dict) -> tuple:
    data = yaml.safe_load((staging / item["run_id"] / "staged_bundle.yaml").read_text(encoding="utf-8"))
    meta = data["sources"][0].get("metadata") or {}
    return meta.get("independence_key"), meta.get("same_bytes_as")


def test_inventory_restages_a_reused_folder_whose_copy_link_changed(monkeypatch, tmp_path: Path):
    """AUDIT-004: b was a copy of a; a gets new bytes after the kill; b's bundle must drop the copy link."""
    staging = tmp_path / "staging"
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    collection_id = service.create(WS, "中斷")["id"]
    service.add_file(collection_id, WS, "drop/c.html", _feed(_html("c", "丙" * 40)))
    for name in ("a", "b"):
        service.add_file(collection_id, WS, f"drop/{name}.html", _feed(_html("same", "同" * 40)))
    _kill_inventory(monkeypatch, service, collection_id, 2)
    service.add_file(collection_id, WS, "drop/a.html", _feed(_html("a", "改" * 40)))
    view = service.inventory(collection_id, WS)
    assert [(i["independence_key"], i.get("same_bytes_as")) for i in view["items"]] \
        == [_bundle_keys(staging, i) for i in view["items"]]


@pytest.mark.parametrize("killed_first_created", [True, False])
def test_exact_copies_share_one_key_when_an_interrupted_inventory_resumes(monkeypatch, tmp_path: Path,
                                                                          killed_first_created: bool):
    """AUDIT-004 / ADR-086: A is killed after x; B imports x's bytes; A resumes. One key for all."""
    staging = tmp_path / "staging"
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = Library(WS, root=tmp_path / "knowledge", staging_root=staging)
    first = service.create(WS, "first")["id"]
    b = service.create(WS, "b")["id"]
    a = first if killed_first_created else b
    b = b if killed_first_created else first
    service.add_file(a, WS, "drop/x.html", _feed(_html("x", "同" * 40)))
    service.add_file(a, WS, "drop/y.html", _feed(_html("y", "乙" * 40)))
    _kill_inventory(monkeypatch, service, a, 1)
    service.add_file(b, WS, "other/x2.html", _feed(_html("x", "同" * 40)))
    bx = service.inventory(b, WS)["items"][0]
    ax = service.inventory(a, WS)["items"][0]
    keys = {ax["independence_key"], _bundle_keys(staging, ax)[0], bx["independence_key"], _bundle_keys(staging, bx)[0]}
    assert len(keys) == 1, keys


def test_owner_order_is_not_the_code_and_survives_a_new_library(tmp_path: Path):
    """The order file is its own record. Codes and shelf rows stay as they were."""
    root = tmp_path / "knowledge"
    library = Library(WS, root=root)
    library.shelve(_source("s-a", "甲"))
    library.shelve(_source("s-b", "乙"))
    library.shelve(_source("s-c", "丙"))
    library.reshelve("s-a", domain="工作", topic="後")
    library.reshelve("s-b", domain="工作", topic="前")
    library.reshelve("s-c", domain="工作", topic="前")
    shelves_before = library.file.read_bytes()
    coded = {item["topic"]: item["code"] for item in library.tree()["domains"][0]["topics"]}
    assert [item["topic"] for item in library.tree()["domains"][0]["topics"]] == ["後", "前"]
    on_front = [item["id"] for item in library.list_sources(domain="工作", topic="前")]
    assert on_front == ["s-b", "s-c"]

    saved = library.set_order(kind="topics", domain="工作", topic="", ids=["前", "沒有", "後"])
    assert saved["v"] == 1 and saved["by"] == "owner" and saved["ids"] == ["前", "後"]
    topics = library.tree()["domains"][0]["topics"]
    assert [item["topic"] for item in topics] == ["前", "後"]
    assert {item["topic"]: item["code"] for item in topics} == coded
    library.set_order(kind="sources", domain="工作", topic="前", ids=["s-c", "s-b", "s-a"])
    assert [item["id"] for item in library.list_sources(domain="工作", topic="前")] == ["s-c", "s-b"]
    assert [item["id"] for item in library.list_sources(domain="工作", topic="後")] == ["s-a"]
    library.set_order(kind="topics", domain="工作", ids=["前", "後"])
    assert sum(1 for line in library.order_file.read_text(encoding="utf-8").splitlines() if line.strip()) == 2
    with pytest.raises(ValueError, match="order_empty"):
        library.set_order(kind="sources", domain="工作", topic="前", ids=["nobody"])

    append_jsonl_line(library.order_file, json.dumps({
        "v": 99, "kind": "topics", "domain": "工作", "topic": "", "ids": ["後", "前"], "by": "owner",
    }, ensure_ascii=False))
    assert [item["topic"] for item in library.tree()["domains"][0]["topics"]] == ["前", "後"]
    assert library.file.read_bytes() == shelves_before

    reloaded = Library(WS, root=root)
    assert [item["topic"] for item in reloaded.tree()["domains"][0]["topics"]] == ["前", "後"]
    assert [item["id"] for item in reloaded.list_sources(domain="工作", topic="前")] == ["s-c", "s-b"]
    assert {item["topic"]: item["code"] for item in reloaded.tree()["domains"][0]["topics"]} == coded
    assert on_front == ["s-b", "s-c"]


def test_http_order_and_markdown_original(monkeypatch, tmp_path: Path):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    collection = core.collections.create(WS, "庫")
    core.collections.add_file(collection["id"], WS, "notes/readme.md", _feed("# 標題\n\n**粗**".encode("utf-8")))
    core.collections.add_file(collection["id"], WS, "notes/page.html", _feed(_html("頁", "甲" * 40)))
    view = core.collections.inventory(collection["id"], WS)
    md = next(row for row in view["items"] if row["path"].endswith(".md"))
    html = next(row for row in view["items"] if row["path"].endswith(".html"))
    md_id = f"source.ingest.{md['run_id']}"
    html_id = f"source.ingest.{html['run_id']}"

    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, detail = _get(f"{base}/v1/library/sources/{md_id}")
        assert status == 200 and detail["source"]["original"]["markdown"] is True
        status, other = _get(f"{base}/v1/library/sources/{html_id}")
        assert status == 200 and other["source"]["original"]["markdown"] is False
        status, moved = _post(f"{base}/v1/library/sources/{md_id}/shelf", {"domain": "工作", "topic": "筆記"})
        assert status == 200 and moved["shelf"]["by"] == "owner"
        _post(f"{base}/v1/library/sources/{html_id}/shelf", {"domain": "工作", "topic": "網頁"})
        status, bad = _post(f"{base}/v1/library/order", {"kind": "topics", "domain": "工作", "ids": ["沒有"]})
        assert status == 400 and bad["error"] == "order_empty"
        status, ordered = _post(f"{base}/v1/library/order", {"kind": "topics", "domain": "工作", "ids": ["網頁", "筆記"]})
        assert status == 200 and ordered["order"]["v"] == 1 and ordered["order"]["by"] == "owner"
        status, tree = _get(f"{base}/v1/library")
        assert status == 200
        assert [item["topic"] for item in tree["domains"][0]["topics"]] == ["網頁", "筆記"]
        req = urllib.request.Request(
            f"{base}/v1/library/sources/{md_id}/original",
            headers={"Origin": "http://localhost:5173"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
        assert body == "# 標題\n\n**粗**"
    finally:
        httpd.shutdown()
