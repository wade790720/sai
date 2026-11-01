"""REALUSE-CORR-003 — lexical selection has to work in Chinese.

Found while rehearsing the first real Knowledge import. Importing a Chinese
note succeeded, activating it succeeded, and then asking Sai about it
retrieved nothing at all: knowledge_basis was empty and the note never
reached the prompt.

The cause is that every lexical selector split text on word boundaries.
Chinese is written without spaces, so a whole sentence becomes ONE token:

    query    我的投資原則是什麼？  ->  {'我的投資原則是什麼'}
    document 現金流優先…          ->  {'現金流優先', '我只投資能在18個月內…'}
    overlap  none                ->  score 0

The only Chinese query that could ever match was a verbatim run of four or
more characters from the document — which requires already knowing what is in
there, and that is exactly the problem Knowledge exists to solve.

Three selectors carried their own copy of the same tokenizer, so Knowledge,
Learned Experience and Personal Context were all equally blind.

Temp dirs only; no provider calls.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.lexical_bridge import tokenize
from sai.text_fold import fold_script
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.personal_context import PersonalContextStore, select_relevant_context

SCOPE = "workspace.cjk"

NOTE_TITLE = "投資筆記：現金流優先"
NOTE_TEXT = (
    "我只投資能在 18 個月內產生正現金流的標的。"
    "不預測市場方向，只計算持有成本與回收期。"
    "2024 年我犯的最大錯誤是買了三個未來會漲的標的，結果每個月都在付持有成本。"
)
EN_TITLE = "Investment notes: cash flow first"
EN_TEXT = (
    "I only invest in assets that produce positive cash flow within 18 months. "
    "I do not predict market direction, I calculate holding cost and payback period."
)


def _store(tmp_path: Path, *, title: str, text: str, source: str) -> WorkspaceKnowledgeStore:
    scope_dir = tmp_path / "knowledge" / SCOPE
    scope_dir.mkdir(parents=True, exist_ok=True)
    bundle_id = f"bundle.workspace.{source}"
    doc = {
        "id": bundle_id, "version": "0.1", "title": title, "description": "cjk probe",
        "created_at": "2026-09-17T00:00:00+08:00",
        "scope": {"kind": "workspace", "id": SCOPE},
        "sources": [{"id": f"source.{source}", "type": "SOURCE", "source_kind": "ARTICLE",
                     "title": title, "authors": [], "published_at": None}],
        "concepts": [],
    }
    (scope_dir / f"{bundle_id}.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (scope_dir / f"{bundle_id}.segments.jsonl").write_text(
        json.dumps({"id": f"{source}.seg.0", "source_ref": f"source.{source}", "ordinal": 0,
                    "text": text, "char_start": 0, "char_end": len(text)},
                   ensure_ascii=False) + "\n", encoding="utf-8")
    return WorkspaceKnowledgeStore(persist=True, persist_dir=tmp_path / "knowledge")


# =====================================================================
# Knowledge
# =====================================================================


@pytest.mark.parametrize("question", [
    "我的投資原則是什麼？",
    "投資原則",
    "我為什麼重視現金流",
    "市場方向要怎麼判斷",
    "持有成本怎麼算",
])
def test_a_chinese_question_retrieves_a_chinese_note(tmp_path: Path, question: str) -> None:
    """Contract: a natural question in the language the note is written in
    must reach the note.

    Counterexample: every one of these scored exactly 0.
    """
    store = _store(tmp_path, title=NOTE_TITLE, text=NOTE_TEXT, source="cashflow")
    items = KnowledgeRetriever(store).retrieve(request_text=question, workspace_id=SCOPE)
    assert items, f"nothing retrieved for {question!r}"
    assert any("現金流" in i.excerpt or "持有成本" in i.excerpt for i in items), (
        f"retrieved something, but not the note: {[i.title for i in items]}")


def test_b_english_retrieval_is_unchanged(tmp_path: Path) -> None:
    """Regression: the fix must not disturb the language that already worked."""
    store = _store(tmp_path, title=EN_TITLE, text=EN_TEXT, source="en")
    retriever = KnowledgeRetriever(store)
    for question in ("what is my investment principle?", "cash flow", "holding cost"):
        items = retriever.retrieve(request_text=question, workspace_id=SCOPE)
        assert items, f"English retrieval broke for {question!r}"


def test_c_an_unrelated_chinese_question_does_not_match_everything(tmp_path: Path) -> None:
    """Bigrams must not turn the selector into a machine that matches anything.

    Two characters overlapping by accident is the obvious failure mode of this
    approach, so the note must still lose to a question about another subject.
    """
    store = _store(tmp_path, title=NOTE_TITLE, text=NOTE_TEXT, source="cashflow")
    items = KnowledgeRetriever(store).retrieve(
        request_text="幫我寫一封辭職信給主管", workspace_id=SCOPE)
    assert not items, f"unrelated question matched the note: {[i.title for i in items]}"


# =====================================================================
# Personal Context and Learned Experience carried the same blindness
# =====================================================================


def test_d_chinese_personal_context_is_selected(tmp_path: Path) -> None:
    store = PersonalContextStore(persist=True, persist_dir=tmp_path / "pc")
    store.create(category="preference", title="投資風格",
                 content="我偏好現金流穩定的標的，不碰高波動的投機性資產。")
    store.create(category="goal", title="今年目標", content="完成 Sai 的知識匯入流程。")

    picked = select_relevant_context(store.list_active(), request_text="我的投資風格是什麼？")
    assert any("現金流" in i.content for i in picked), (
        f"Chinese personal context not selected: {[i.title for i in picked]}")


def test_e_chinese_learned_experience_is_retrieved(tmp_path: Path) -> None:
    from sai.runtime.learning import retrieve_learned_experience

    memory = MemoryStore(persist=True, persist_dir=tmp_path / "mem")
    memory.append(MemoryRecord(
        kind=MemoryRecordKind.PATTERN.value, workspace_id="workspace.cjk",
        title="重新設計介面時使用者多次否決",
        content="過去三次大幅重繪介面都被否決，偏好小步局部調整。",
        status="CANDIDATE", source_run_ids=["run_a", "run_b"],
    ))
    items = retrieve_learned_experience(
        request_text="我想重新設計整個介面", workspace_id="workspace.cjk", memory=memory)
    assert items, "Chinese learned experience was not retrieved"


# =====================================================================
# One tokenizer, not three
# =====================================================================


def test_f_every_selector_shares_one_tokenizer() -> None:
    """Three private copies are how this got half-fixed in the first place."""
    import sai.runtime.knowledge_retriever as kr
    import sai.runtime.learning as ln
    import sai.runtime.personal_context as pc

    for module in (kr, ln, pc):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "from sai.runtime.lexical_bridge import" in source, (
            f"{module.__name__} must use the shared tokenizer")
        assert "_TOKEN_RE = re.compile" not in source, (
            f"{module.__name__} still defines its own tokenizer")


def test_g_tokenizer_behaviour() -> None:
    # Chinese: overlapping character bigrams, so a sub-phrase can match.
    # INGEST-CLEAN-001: tokens are folded to Simplified before matching.
    assert fold_script("投資") in tokenize("我的投資原則")
    assert fold_script("原則") in tokenize("我的投資原則")
    assert tokenize("我的投資原則") == tokenize("我的投资原则")
    # Latin is untouched — whole words, lowercased.
    assert tokenize("Cash Flow first") == {"cash", "flow", "first"}
    # Mixed scripts keep both halves usable.
    mixed = tokenize("投資 ROI 分析")
    assert "roi" in mixed and fold_script("投資") in mixed
    # Degenerate input must not explode.
    assert tokenize("") == set()
    assert tokenize("錢") == {fold_script("錢")}
    assert tokenize("   ") == set()
