"""INGEST-CLEAN-001 — 簡繁 folding for matching, boilerplate removal, garbled-text flag.

No model calls. Temp roots only (TEST-ISOLATION-001).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from sai.cognition.grounding import SourceMaterial, check_support
from sai.knowledge.concept_key import same_concept
from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.ingestion.normalize import strip_boilerplate
from sai.knowledge.ingestion.quality import is_low_quality, text_quality
from sai.knowledge.library import UNCLASSIFIED, Library
from sai.knowledge.library_search import search_sources
from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.lexical_bridge import has_knowledge_seeking_intent, tokenize
from sai.text_fold import fold_script

pytestmark = pytest.mark.quick

WS = "workspace.local-default"
TRAD_BODY = "定價策略決定了產品的利潤空間，頭髮護理產品的定價尤其敏感。"
SIMP_BODY = "现金流管理是企业经营的核心，应收账款周转决定现金流。"


# -- 1. folding -------------------------------------------------------------------------


def test_fold_is_many_to_one_and_leaves_simplified_alone() -> None:
    assert fold_script("發展 頭髮 定價") == "发展 头发 定价"
    assert fold_script(SIMP_BODY) == SIMP_BODY
    assert tokenize("定價") == tokenize("定价") == {"定价"}
    assert has_knowledge_seeking_intent("根据知识库回答")


def test_concept_key_folds_traditional_and_simplified() -> None:
    assert same_concept("定价", "定價")
    assert same_concept("應收帳款周轉", "应收帐款周转")  # characters the old 120-pair table did not cover


def _workspace(root: Path, sources: dict[str, tuple[str, str]]) -> Path:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)
    bundle = KnowledgeBundle(
        id="bundle.eval", scope=scope, created_at="2026-11-01T00:00:00+00:00",
        sources=[Source(id=sid, source_kind=SourceKind.ARTICLE, title=t) for sid, (t, _) in sources.items()],
    )
    d = root / WS
    d.mkdir(parents=True, exist_ok=True)
    (d / "bundle.eval.yaml").write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True),
                                        encoding="utf-8")
    with (d / "bundle.eval.segments.jsonl").open("w", encoding="utf-8") as f:
        for i, (sid, (_t, text)) in enumerate(sources.items()):
            f.write(json.dumps({"id": f"segment.{i:04d}", "ordinal": i, "text": text, "heading": None,
                                "char_start": 0, "char_end": len(text), "source_ref": sid,
                                "content_hash": hashlib.sha256(text.encode()).hexdigest()},
                               ensure_ascii=False) + "\n")
    return root


@pytest.fixture
def retriever(tmp_path: Path) -> KnowledgeRetriever:
    root = _workspace(tmp_path / "ws", {
        "source.trad": ("定價筆記", TRAD_BODY),
        "source.simp": ("现金流笔记", SIMP_BODY),
        "source.other": ("Garden", "Water the tomato plants in the morning."),
    })
    return KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=root))


def test_retriever_simplified_query_finds_traditional_source(retriever: KnowledgeRetriever) -> None:
    got = retriever.retrieve(request_text="产品定价策略", workspace_id=WS)
    assert "source.trad" in {i.source_id for i in got}
    # The excerpt is the stored text, never the folded one.
    assert any(i.excerpt == TRAD_BODY for i in got if i.source_id == "source.trad")


def test_retriever_traditional_query_finds_simplified_source(retriever: KnowledgeRetriever) -> None:
    got = retriever.retrieve(request_text="現金流管理怎麼做", workspace_id=WS)
    assert "source.simp" in {i.source_id for i in got}
    assert all(i.excerpt == SIMP_BODY for i in got if i.source_id == "source.simp")


def _library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, texts: dict[str, tuple[str, str]]) -> Library:
    library = Library(WS, root=tmp_path / "knowledge", staging_root=tmp_path / "staging")
    for sid, (title, _body) in texts.items():
        source = Source(id=sid, source_kind=SourceKind.ARTICLE, title=title)
        library._cache[sid] = source
        assert library.shelve(source, by="owner", domain=UNCLASSIFIED, topic="notes", reason="test")
    monkeypatch.setattr(Library, "_text", lambda self, sid: texts.get(sid, ("", ""))[1])
    return library


def test_library_search_crosses_traditional_and_simplified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    library = _library(tmp_path, monkeypatch, {
        "source.ingest.trad": ("定價筆記", TRAD_BODY),
        "source.ingest.simp": ("现金流笔记", SIMP_BODY),
    })
    by_simp = search_sources(library, q="定价")
    assert by_simp.fallback == "direct" and [r["id"] for r in by_simp.sources] == ["source.ingest.trad"]
    by_trad = search_sources(library, q="應收賬款")
    assert by_trad.fallback == "direct" and [r["id"] for r in by_trad.sources] == ["source.ingest.simp"]
    assert by_simp.sources[0]["title"] == "定價筆記"  # display stays as written


def test_quote_verification_still_needs_the_original_text() -> None:
    material = SourceMaterial(id="M1", ref="source.trad", title="定價筆記", authority="WORKSPACE",
                              kind="workspace", text=TRAD_BODY)
    found, why = check_support("定價決定利潤空間", "M1", "定價策略決定了產品的利潤空間", [material])
    assert found is not None and why is None
    # A folded (Simplified) quote is not what the source says: verification is unchanged.
    found, why = check_support("定价决定利润空间", "M1", fold_script("定價策略決定了產品的利潤空間"), [material])
    assert found is None


# -- 2. boilerplate -----------------------------------------------------------------------

WEB_CLIP = """Home | Blog | About | Contact
登入 / 註冊
[首頁](/) · [文章](/posts) · [關於](/about)

# 定價的三個原則

第一，定價要反映價值，而不是成本。

第二，訂閱制的定價要看留存率。登入次數是留存的先行指標。

第三，價格錨點會改變顧客的感受。

第四，折扣是一種訊號，用多了顧客會等下一次折扣。

第五，免費方案要有明確的升級理由。

第六，漲價前先說清楚多了什麼價值。

第七，每季檢查一次價格與競品的差距。

上一篇：如何寫產品文案
分享到 Facebook
© 2026 Example Media 版權所有
Privacy Policy | Terms of Use | Cookie Settings
"""


def test_web_clip_loses_nav_and_footer_but_keeps_body() -> None:
    text, pages, report = strip_boilerplate(WEB_CLIP)
    assert pages is None
    for gone in ("Home | Blog", "登入 / 註冊", "[首頁]", "上一篇", "分享到", "版權所有", "Privacy Policy"):
        assert gone not in text
    # Body lines stay, including one that mentions 登入 and 訂閱 in the middle of the text.
    for kept in ("# 定價的三個原則", "定價要反映價值", "訂閱制的定價要看留存率。登入次數", "價格錨點"):
        assert kept in text
    assert report["removed_lines"] == 7 and report["by_reason"] == {"web_chrome": 7}
    assert "Home | Blog | About | Contact" in report["samples"]


def _pdf(pages_text: list[str]) -> tuple[str, list[list[int]]]:
    parts, bounds, offset = [], [], 0
    for page in pages_text:
        if parts:
            offset += 2
        bounds.append([offset, offset + len(page)])
        parts.append(page)
        offset += len(page)
    return "\n\n".join(parts), bounds


def _page_body(first: str) -> str:
    topic = first[:4]
    return "\n".join([first, f"{topic}每月要比對一次。", f"{topic}的差異要寫下原因。",
                      f"{topic}至少看十三週。", f"{topic}的重大變動先經過核准。"])


def test_pdf_loses_running_header_footer_and_page_numbers_but_keeps_body() -> None:
    body = ["現金流是企業的血液。", "應收帳款要每週追蹤。", "存貨週轉影響現金流。", "結論：先看現金，再看利潤。"]
    pages_text = [f"財務管理手冊 2026 版\n第 {n} 章 現金流\n{_page_body(line)}\n本文件僅供內部使用\n- {n} -"
                  for n, line in enumerate(body, start=1)]
    raw, bounds = _pdf(pages_text)
    text, pages, report = strip_boilerplate(raw, bounds)
    assert "財務管理手冊" not in text and "僅供內部使用" not in text and "- 2 -" not in text
    for line in body:
        assert line in text
    # Chapter lines repeat with only the number changing: they are running headers too.
    assert report["by_reason"]["page_number"] == 4
    # The page map is rebuilt: each page's text is exactly its body.
    assert [text[a:b] for a, b in pages] == [_page_body(line) for line in body]


def test_removal_is_refused_when_it_would_take_too_much() -> None:
    raw = "Home | Blog | About\nLogin\nSubscribe\n短正文。"
    text, _pages, report = strip_boilerplate(raw)
    assert text == raw and report["skipped"] and report["removed_lines"] == 0


def test_pipeline_records_removed_lines_and_quality(tmp_path: Path) -> None:
    src = tmp_path / "clip.md"
    src.write_text(WEB_CLIP, encoding="utf-8")
    run = run_ingestion(
        IngestionRequest(source_path=str(src),
                         requested_destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)),
        staging_root=tmp_path / "staging",
    )
    art = Path(run.artifact_dir)
    assert "Privacy Policy" not in (art / "normalized.txt").read_text(encoding="utf-8")
    manifest = json.loads((art / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["normalization_version"] == "normalize.v2"
    assert manifest["boilerplate"]["removed_lines"] == 7 and "removed" not in manifest["boilerplate"]
    assert len(json.loads((art / "boilerplate.json").read_text(encoding="utf-8"))["removed"]) == 7
    assert manifest["text_quality"]["low_quality"] is False
    staged = yaml.safe_load((art / "staged_bundle.yaml").read_text(encoding="utf-8"))
    assert staged["sources"][0]["metadata"]["text_quality"] == {"low_quality": False, "flags": []}


# -- 3. garbled text ----------------------------------------------------------------------

CLEAN = ("我們今天要討論現金流管理與定價策略，這是公司經營的重要問題。"
         "學習閱讀財務報表可以幫助你做出更好的決策。Cash flow comes first.") * 3


def test_mojibake_is_flagged_and_clean_text_is_not() -> None:
    assert text_quality(CLEAN)["low_quality"] is False
    # UTF-8 bytes read as Big5, the way a wrong decoder shows them (unknown bytes dropped).
    garbled = CLEAN.encode("utf-8").decode("cp950", errors="ignore")
    q = text_quality(garbled)
    assert q["low_quality"] is True and "big5_mojibake_ratio" in q["flags"]
    assert is_low_quality(q)
    assert "replacement_ratio" in text_quality(CLEAN.encode("utf-8").decode("cp950", errors="replace"))["flags"]
    assert "latin1_mojibake_ratio" in text_quality(("Café résumé — naïve " * 5).encode("utf-8").decode("cp1252"))["flags"]
    assert "spaced_cjk_ratio" in text_quality(" ".join("現金流是企業的血液應收帳款要每週追蹤") + "。")["flags"]


def test_bulk_activation_holds_a_garbled_source() -> None:
    from types import SimpleNamespace

    from sai.runtime.server import _activate_collection

    marked: list[list[str]] = []
    core = SimpleNamespace(
        workspace_id=WS,
        knowledge=SimpleNamespace(root=None, reload=lambda: None),
        collections=SimpleNamespace(mark_activated=lambda cid, ws, runs: marked.append(runs) or {}),
    )
    garbled = {"path": "a.txt", "run_id": "c-0001",
               "text_quality": {"low_quality": True, "flags": ["big5_mojibake_ratio"]}}
    out = _activate_collection(core, "c", [garbled])
    assert out["activated"] == [] and marked == [[]]
    assert out["held"] == [{"path": "a.txt", "run_id": "c-0001", "reason": "low_text_quality",
                            "flags": ["big5_mojibake_ratio"]}]


def test_garbled_source_is_flagged_in_the_run(tmp_path: Path) -> None:
    src = tmp_path / "garbled.txt"
    src.write_text(CLEAN.encode("utf-8").decode("cp950", errors="ignore"), encoding="utf-8")
    run = run_ingestion(
        IngestionRequest(source_path=str(src),
                         requested_destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=WS)),
        staging_root=tmp_path / "staging",
    )
    assert run.text_quality["low_quality"] is True
    assert any("garbled" in w for w in run.warnings)
