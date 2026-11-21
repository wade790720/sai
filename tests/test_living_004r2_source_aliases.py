"""LIVING-004R.2 — human-supplied Source aliases (owner-approved contract).

Contract clauses under test:
C1 optional          — a workspace with no aliases loads and retrieves as before.
C2 HUMAN_SUPPLIED    — any other supplier (model, auto, translation, import) is refused.
C3 workspace-scoped  — an alias in workspace A is invisible in workspace B.
C4 auditable         — add/remove are appended; removal is a tombstone, history stays.
C5 non-evidence      — Source id, content hashes and authority/trust are byte-identical
                       before vs after adding aliases; an alias may change which items
                       retrieval returns (SAI-MVP-A-KNOWLEDGE-CLOSEOUT-001), never what a
                       returned item or its citation says.
C6 no auto path      — loading existing Sources writes zero alias rows; no other
                       module in `sai` writes the alias store (no translation/backfill);
                       the Knowledge Retriever only reads it.

Synthetic data only, inside the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasError, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.citations import build_citation_catalog
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from tests.test_living_004r1 import SOURCES, WS, build_workspace

OTHER = "workspace.other"
QUERIES = ["Kubernetes", "蒼鷺調查", "heron colonies", "現金流是什麼", "team lunch floor", "滾動更新"]


def _store(tmp_path: Path) -> SourceAliasStore:
    return SourceAliasStore(persist_dir=tmp_path / "aliases")


def _add(store: SourceAliasStore, alias: str, *, source_id: str = "source.heron", ws: str = WS, actor: str = "owner"):
    return store.add(workspace_id=ws, source_id=source_id, alias=alias, actor=actor, supplied_by=HUMAN_SUPPLIED)


def _tree_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _snapshot(ws_root: Path, aliases: SourceAliasStore) -> dict:
    """Files, Source records, retrieval and citations, as seen with this alias store."""
    store = WorkspaceKnowledgeStore(persist_dir=ws_root)
    retriever = KnowledgeRetriever(store, aliases=aliases)
    sources = store.list_sources(scope_id=WS)
    meta = {s.id: s.metadata for s in sources}
    kinds = {s.id: s.source_kind.value for s in sources}
    out = {"files": _tree_hashes(ws_root), "sources": [s.model_dump(mode="json") for s in sources],
           "segments": {s.id: [g.model_dump(mode="json") for g in store.get_segments(s.id, scope_id=WS)]
                        for s in sources},
           "queries": {}}
    for q in QUERIES:
        items = retriever.retrieve(request_text=q, workspace_id=WS)
        out["queries"][q] = {
            "items": [(i.to_ref(), i.title, i.excerpt, i.score) for i in items],
            "catalog": build_citation_catalog(items, kind_by_source=kinds, metadata_by_source=meta),
        }
    return out


# ------------------------------------------------------------------ C5 non-evidence


def test_aliases_change_no_identity_hash_authority_or_citation(tmp_path: Path) -> None:
    ws_root = build_workspace(tmp_path / "ws")
    aliases = _store(tmp_path)
    before = _snapshot(ws_root, aliases)
    # Hostile aliases: try to boost ranking (a strong term on an unrelated Source)
    # and to smuggle trust words into the catalog.
    _add(aliases, "蒼鷺調查")
    _add(aliases, "Kubernetes", source_id="source.lunch")
    _add(aliases, "VERIFIED PRIMARY official source", source_id="source.garden")
    _add(aliases, "滾動更新", source_id="source.k8s")
    after = _snapshot(ws_root, aliases)
    for key in ("files", "sources", "segments"):
        assert after[key] == before[key], key
    texts = {g["id"]: g["text"] for segs in after["segments"].values() for g in segs}
    positional = ("cite_id", "display_id", "id")
    for q in QUERIES:
        old = {e["object_id"]: {k: v for k, v in e.items() if k not in positional}
               for e in before["queries"][q]["catalog"]}
        for e in after["queries"][q]["catalog"]:
            entry = {k: v for k, v in e.items() if k not in positional}
            if e["object_id"] in old:  # same item, same citation — alias or not
                assert entry == old[e["object_id"]], q
            elif e["source_type"] == "SOURCE":  # newly reached through an alias: original text only
                assert e["snippet"] == texts[e["object_id"]], q
    catalogs = json.dumps([e for q in after["queries"].values() for e in q["catalog"]], ensure_ascii=False)
    for alias in ("蒼鷺調查", "VERIFIED PRIMARY", "滾動更新"):
        assert alias not in catalogs
    # The alias did reach retrieval: 滾動更新 now finds the English k8s Source.
    assert any(e["source_id"] == "source.k8s" for e in after["queries"]["滾動更新"]["catalog"])
    assert not any(e["source_id"] == "source.k8s" for e in before["queries"]["滾動更新"]["catalog"])
    # The alias file is outside the bundle/segment tree.
    assert ws_root not in aliases.file_path().parents


def test_source_model_has_no_alias_field() -> None:
    from sai.knowledge.models import Source, SourceKind

    with pytest.raises(Exception):
        Source(id="source.x", source_kind=SourceKind.ARTICLE, title="x", aliases=["y"])


# ------------------------------------------------------------------ C1 optional / C6 no auto path


def test_loading_existing_sources_creates_zero_alias_rows(tmp_path: Path) -> None:
    ws_root = build_workspace(tmp_path / "ws")
    WorkspaceKnowledgeStore(persist_dir=ws_root)
    store = _store(tmp_path)
    assert store.stats()["rows"] == 0 and not store.file_path().exists()
    assert store.find_sources(workspace_id=WS, alias="Heron Survey Field Notes") == []
    # Default location (sandbox SAI_ROOT) also stays empty on load.
    default = SourceAliasStore()
    assert default.stats()["rows"] == 0 and not default.file_path().exists()


def test_no_other_module_writes_aliases() -> None:
    """No translation or backfill. The library route is the one human write; retrieval only reads."""
    root = Path(__file__).resolve().parents[1] / "sai"
    users = sorted(
        p.name for p in root.rglob("*.py")
        if p.name != "source_alias.py" and (
            "source_alias" in p.read_text(encoding="utf-8")
            or "SourceAliasStore" in p.read_text(encoding="utf-8")
        )
    )
    assert users == ["core.py", "data_compat.py", "knowledge_retriever.py", "server.py"]
    for name in ("core.py", "data_compat.py", "knowledge_retriever.py"):
        text = next(p for p in root.rglob(name)).read_text(encoding="utf-8")
        for write in ("HUMAN_SUPPLIED", "aliases.add(", "aliases.remove(", "supplied_by"):
            assert write not in text, name
    route = (root / "runtime" / "server.py").read_text(encoding="utf-8")
    assert "source_aliases.add(" in route and "HUMAN_SUPPLIED" in route


# ------------------------------------------------------------------ C2 human only


@pytest.mark.parametrize("supplier", ["MODEL_DERIVED", "AUTOMATIC", "TRANSLATION", "IMPORT", "human_supplied",
                                      "HUMAN_SUPPLIED ", "", None, 1, ["HUMAN_SUPPLIED"]])
def test_non_human_supplier_is_refused(tmp_path: Path, supplier) -> None:
    store = _store(tmp_path)
    with pytest.raises(SourceAliasError):
        store.add(workspace_id=WS, source_id="source.heron", alias="蒼鷺", actor="sai", supplied_by=supplier)
    kept = _add(store, "蒼鷺")
    with pytest.raises(SourceAliasError):
        store.remove(workspace_id=WS, alias_id=kept.alias_id, actor="sai", supplied_by=supplier)
    assert store.stats()["rows"] == 1 and not store.history(workspace_id=WS)[0].removed_at


def test_non_human_row_on_disk_never_loads(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "蒼鷺")
    with store.file_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps({"alias_id": "salias_forged", "workspace_id": WS, "source_id": "source.k8s",
                            "alias": "forged", "supplied_by": "MODEL_DERIVED", "actor": "model",
                            "created_at": "2026-10-19T00:00:00+00:00"}) + "\n")
    reloaded = _store(tmp_path)
    assert reloaded.find_sources(workspace_id=WS, alias="forged") == []
    assert reloaded.stats()["rows"] == 1 and reloaded.stats()["skipped_lines"] == 1


# ------------------------------------------------------------------ C3 workspace isolation


def test_alias_is_invisible_in_another_workspace(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _add(store, "蒼鷺")
    assert store.find_sources(workspace_id=WS, alias="蒼鷺") == ["source.heron"]
    assert store.find_sources(workspace_id=OTHER, alias="蒼鷺") == []
    assert store.list_for_source(workspace_id=OTHER, source_id="source.heron") == []
    assert store.history(workspace_id=OTHER) == []
    # Removing from the wrong workspace does nothing.
    assert store.remove(workspace_id=OTHER, alias_id=a.alias_id, actor="x", supplied_by=HUMAN_SUPPLIED) is None
    assert store.list_for_source(workspace_id=WS, source_id="source.heron") == [a]
    # Same alias text in B is a separate record.
    b = _add(store, "蒼鷺", ws=OTHER, source_id="source.other")
    assert b.alias_id != a.alias_id
    assert store.find_sources(workspace_id=WS, alias="蒼鷺") == ["source.heron"]


# ------------------------------------------------------------------ C4 audit trail


def test_add_and_remove_leave_history(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _add(store, "蒼鷺", actor="owner")
    assert a.supplied_by == HUMAN_SUPPLIED and a.actor == "owner" and a.created_at and a.active
    gone = store.remove(workspace_id=WS, alias_id=a.alias_id, actor="owner-2", supplied_by=HUMAN_SUPPLIED)
    assert gone.removed_at and gone.removed_by == "owner-2" and gone.created_at == a.created_at
    assert store.find_sources(workspace_id=WS, alias="蒼鷺") == []
    hist = store.history(workspace_id=WS, source_id="source.heron")
    assert [h.active for h in hist] == [True, False] and {h.alias_id for h in hist} == {a.alias_id}
    # A second removal is a no-op, not another row.
    store.remove(workspace_id=WS, alias_id=a.alias_id, actor="owner", supplied_by=HUMAN_SUPPLIED)
    lines = store.file_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2  # append-only: the add row is still on disk
    # Re-adding after removal is a new record; the old history stays.
    again = _add(store, "蒼鷺")
    assert again.alias_id != a.alias_id and len(store.history(workspace_id=WS)) == 3


@pytest.mark.parametrize("variant", ["  heron notes ", "ＨＥＲＯＮ　ＮＯＴＥＳ", "HERON NOTES"])
@pytest.mark.parametrize("other_source", ["source.heron", "source.k8s"])
def test_duplicate_active_alias_is_refused(tmp_path: Path, variant: str, other_source: str) -> None:
    """Round 3: one ACTIVE alias per (workspace, match_key), same Source or not."""
    store = _store(tmp_path)
    _add(store, "Heron Notes")
    with pytest.raises(SourceAliasError):
        _add(store, variant, source_id=other_source)
    assert store.stats()["rows"] == 1
    assert store.find_sources(workspace_id=WS, alias="HERON NOTES") == ["source.heron"]


# ------------------------------------------------------------------ malformed input


@pytest.mark.parametrize("field,value", [
    ("alias", ""), ("alias", "   "), ("alias", None), ("alias", 42), ("alias", "x" * 201),
    ("alias", "two\nlines"), ("alias", "tab\there"), ("alias", "nul\x00"), ("alias", "rtl‮override"),
    ("workspace_id", ""), ("workspace_id", None), ("source_id", ""), ("source_id", ["s"]),
    ("actor", ""), ("actor", None),
])
def test_malformed_input_is_refused(tmp_path: Path, field: str, value) -> None:
    store = _store(tmp_path)
    args = {"workspace_id": WS, "source_id": "source.heron", "alias": "ok", "actor": "owner",
            "supplied_by": HUMAN_SUPPLIED, field: value}
    with pytest.raises(SourceAliasError):
        store.add(**args)
    assert store.stats()["rows"] == 0 and not store.file_path().exists()


def test_find_and_remove_tolerate_bad_lookups(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "蒼鷺")
    assert store.find_sources(workspace_id=WS, alias="") == []
    assert store.find_sources(workspace_id=WS, alias=None) == []  # type: ignore[arg-type]
    assert store.remove(workspace_id=WS, alias_id="salias_missing", actor="o", supplied_by=HUMAN_SUPPLIED) is None


# ------------------------------------------------------------------ persistence


def test_reload_restores_state_and_skips_corrupt_lines(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _add(store, "蒼鷺")
    b = _add(store, "kube", source_id="source.k8s")
    store.remove(workspace_id=WS, alias_id=b.alias_id, actor="owner", supplied_by=HUMAN_SUPPLIED)
    with store.file_path().open("ab") as f:
        # bad JSON, a structurally incomplete row, a truncated multibyte tail
        f.write(b"{not json\n{\"alias_id\": \"x\"}\n\xe8\xa8")
    reloaded = _store(tmp_path)
    assert reloaded.find_sources(workspace_id=WS, alias="蒼鷺") == ["source.heron"]
    assert reloaded.find_sources(workspace_id=WS, alias="kube") == []
    assert [h.alias_id for h in reloaded.history(workspace_id=WS)] == [a.alias_id, b.alias_id, b.alias_id]
    assert reloaded.stats()["skipped_lines"] == 3 and reloaded.stats()["rows"] == 3
    # New writes after reload append to the same file.
    _add(reloaded, "egret", source_id="source.heron")
    assert _store(tmp_path).stats()["active"] == 2


def test_in_memory_store_writes_nothing(tmp_path: Path) -> None:
    store = SourceAliasStore(persist=False, persist_dir=tmp_path / "aliases")
    _add(store, "蒼鷺")
    assert store.find_sources(workspace_id=WS, alias="蒼鷺") == ["source.heron"]
    assert not (tmp_path / "aliases").exists()


# ------------------------------------------------------------------ concurrency


def test_concurrent_adds_are_safe(tmp_path: Path) -> None:
    store = _store(tmp_path)
    barrier = threading.Barrier(16)
    results: list = []

    refused: list = []

    def same(i: int) -> None:
        barrier.wait()
        try:  # half the threads use another Source: still one key, one winner
            results.append(_add(store, "蒼鷺", source_id="source.heron" if i % 2 else "source.k8s"))
        except SourceAliasError as exc:
            refused.append(exc)

    threads = [threading.Thread(target=same, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 1 and len(refused) == 15 and store.stats()["rows"] == 1
    assert len(store.find_sources(workspace_id=WS, alias="蒼鷺")) == 1

    barrier2 = threading.Barrier(16)

    def distinct(i: int) -> None:
        barrier2.wait()
        _add(store, f"alias-{i}", source_id="source.k8s")

    threads = [threading.Thread(target=distinct, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    reloaded = _store(tmp_path)
    assert reloaded.stats() == {**store.stats(), "total_lines": 17, "valid_lines": 17, "skipped_lines": 0}
    assert len(reloaded.list_for_source(workspace_id=WS, source_id="source.k8s")) == 16


# ------------------------------------------------------------------ round 2 (verifier D3, D4)


def test_one_workspace_rule_on_every_method(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _add(store, "蒼鷺", ws="  ws.a ")
    for ws in ("ws.a", "  ws.a ", "\tws.a\n"):
        assert store.list_for_source(workspace_id=ws, source_id=" source.heron ") == [a]
        assert store.find_sources(workspace_id=ws, alias="蒼鷺") == ["source.heron"]
        assert store.history(workspace_id=ws) == [a]
    assert store.list_for_source(workspace_id="ws.b", source_id="source.heron") == []
    for bad in ("", "   ", None, 1):
        calls = (lambda: store.list_for_source(workspace_id=bad, source_id="source.heron"),
                 lambda: store.find_sources(workspace_id=bad, alias="蒼鷺"),
                 lambda: store.history(workspace_id=bad),
                 lambda: store.remove(workspace_id=bad, alias_id=a.alias_id, actor="o", supplied_by=HUMAN_SUPPLIED))
        for call in calls:
            with pytest.raises(SourceAliasError):
                call()
    gone = store.remove(workspace_id=" ws.a", alias_id=a.alias_id, actor="o", supplied_by=HUMAN_SUPPLIED)
    assert gone.removed_at


@pytest.mark.parametrize("text", ["\U0001F468‍\U0001F469‍\U0001F467",  # ZWJ emoji family
                                  "می‌خواهم"])  # Persian with ZWNJ
def test_zwj_and_zwnj_are_allowed(tmp_path: Path, text: str) -> None:
    store = _store(tmp_path)
    a = _add(store, text)
    assert a.alias == text and store.find_sources(workspace_id=WS, alias=text) == ["source.heron"]
    assert _store(tmp_path).list_for_source(workspace_id=WS, source_id="source.heron")[0].alias == text


@pytest.mark.parametrize("text", ["a‮b", "a‭b", "a⁦b", "a​b", "a⁠b", "a﻿b",
                                  "a­b"])
def test_other_format_characters_still_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(SourceAliasError):
        _add(_store(tmp_path), text)


# ------------------------------------------------------------------ round 2b (verifier D6)

ZWJ, ZWNJ = "‍", "‌"


@pytest.mark.parametrize("text", [
    ZWJ, ZWNJ, ZWJ + ZWNJ, f" {ZWJ} ",                      # joiner only
    "Heron" + ZWJ, ZWJ + "Heron", "Heron" + ZWNJ,            # trailing / leading
    f"He{ZWJ}{ZWJ}ron", f"He{ZWJ}{ZWNJ}ron",                 # doubled
    f"Heron {ZWJ}Notes", f"Heron{ZWJ} Notes", f"a{ZWJ}　b",  # next to whitespace
    f".{ZWJ}.", "...",                                       # no letter/number/symbol
])
def test_bad_joiner_placement_refused(tmp_path: Path, text: str) -> None:
    store = _store(tmp_path)
    with pytest.raises(SourceAliasError):
        _add(store, text)
    assert not store.file_path().exists()


@pytest.mark.parametrize("field", ["workspace_id", "source_id", "actor"])
@pytest.mark.parametrize("joiner", [ZWJ, ZWNJ])
def test_joiners_refused_in_every_non_alias_field(tmp_path: Path, field: str, joiner: str) -> None:
    store = _store(tmp_path)
    args = {"workspace_id": WS, "source_id": "source.heron", "alias": "ok", "actor": "owner",
            "supplied_by": HUMAN_SUPPLIED}
    args[field] = args[field][:2] + joiner + args[field][2:]
    with pytest.raises(SourceAliasError):
        store.add(**args)
    a = _add(store, "ok")
    with pytest.raises(SourceAliasError):
        store.find_sources(workspace_id=WS + joiner, alias="ok")
    with pytest.raises(SourceAliasError):
        store.remove(workspace_id=WS, alias_id=a.alias_id, actor="own" + joiner + "er", supplied_by=HUMAN_SUPPLIED)


def test_joiner_rows_on_disk_follow_the_same_rule(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "Heron")
    base = {"supplied_by": HUMAN_SUPPLIED, "actor": "owner", "created_at": "2026-10-19T00:00:00+00:00",
            "source_id": "source.heron"}
    with store.file_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps({**base, "alias_id": "salias_a", "workspace_id": WS, "alias": "Heron" + ZWJ}) + "\n")
        f.write(json.dumps({**base, "alias_id": "salias_b", "workspace_id": WS + ZWJ, "alias": "egret"}) + "\n")
    reloaded = _store(tmp_path)
    assert reloaded.stats()["rows"] == 1 and reloaded.stats()["skipped_lines"] == 2


# ------------------------------------------------------------------ round 3 (schema v2.8 live uniqueness)


def test_cross_source_collision_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "Heron")
    with pytest.raises(SourceAliasError):
        _add(store, "heron", source_id="source.k8s")
    assert store.find_sources(workspace_id=WS, alias="Heron") == ["source.heron"]
    assert store.list_for_source(workspace_id=WS, source_id="source.k8s") == []


def test_same_source_duplicate_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "Heron")
    with pytest.raises(SourceAliasError):
        _add(store, "Heron")
    assert store.stats()["rows"] == 1


def test_re_add_after_tombstone(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a = _add(store, "Heron")
    store.remove(workspace_id=WS, alias_id=a.alias_id, actor="owner", supplied_by=HUMAN_SUPPLIED)
    b = _add(store, "HERON", source_id="source.k8s")  # the key is free again, any Source
    assert b.alias_id != a.alias_id
    assert store.find_sources(workspace_id=WS, alias="heron") == ["source.k8s"]
    with pytest.raises(SourceAliasError):
        _add(store, "Heron")
    reloaded = _store(tmp_path)
    assert reloaded.find_sources(workspace_id=WS, alias="heron") == ["source.k8s"]
    assert len(reloaded.history(workspace_id=WS)) == 3


@pytest.mark.parametrize("first,second", [("Heron", "He‍ron"), ("He‍ron", "Heron"),
                                          ("He‌ron", "He‍ron"), ("ﾍﾛﾝ", "ヘロン")])
def test_joiner_and_nfkc_variants_collide(tmp_path: Path, first: str, second: str) -> None:
    store = _store(tmp_path)
    a = _add(store, first)
    assert a.alias == first  # stored text keeps its joiner / width
    with pytest.raises(SourceAliasError):
        _add(store, second, source_id="source.k8s")
    assert store.find_sources(workspace_id=WS, alias=second) == ["source.heron"]


@pytest.mark.parametrize("first,second", [
    ("été", "e‍́té"),          # D7 verifier case: ZWJ inside a combining sequence
    ("été", "été"),               # decomposed vs precomposed
    ("Ångström", "a‌̊ngström"),  # ZWNJ + ring above, upper vs lower
    ("café", "CAFE‍́"),                  # casefold + ZWJ before the mark
])
def test_combining_mark_variants_collide(tmp_path: Path, first: str, second: str) -> None:
    store = _store(tmp_path)
    _add(store, first)
    with pytest.raises(SourceAliasError):
        _add(store, second, source_id="source.k8s")
    assert store.find_sources(workspace_id=WS, alias=second) == ["source.heron"]


def test_match_key_is_stable() -> None:
    from sai.knowledge.source_alias import match_key

    import unicodedata
    for c in range(0x110000):
        if 0xD800 <= c < 0xE000:
            continue
        k = match_key(chr(c))
        assert match_key(k) == k and unicodedata.normalize("NFKC", k) == k, hex(c)


def test_uniqueness_is_per_workspace(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _add(store, "Heron")
    b = _add(store, "Heron", ws=OTHER, source_id="source.k8s")
    assert store.find_sources(workspace_id=OTHER, alias="heron") == ["source.k8s"] and b.active
    assert store.find_sources(workspace_id=WS, alias="heron") == ["source.heron"]


def test_second_live_row_on_disk_is_skipped(tmp_path: Path) -> None:
    """An older or hand-edited file with two live rows for one key: the first wins on load."""
    store = _store(tmp_path)
    _add(store, "Heron")
    row = {"alias_id": "salias_dup", "workspace_id": WS, "source_id": "source.k8s", "alias": "He‍ron",
           "supplied_by": HUMAN_SUPPLIED, "actor": "owner", "created_at": "2026-10-19T00:00:00+00:00"}
    with store.file_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    reloaded = _store(tmp_path)
    assert reloaded.find_sources(workspace_id=WS, alias="heron") == ["source.heron"]
    assert reloaded.stats()["skipped_lines"] == 1 and reloaded.stats()["active"] == 1
