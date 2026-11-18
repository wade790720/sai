"""RUNTIME-CHAT-001.1 — Citation alignment & natural zh-TW prose style."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from sai.runtime.citations import finalize_citations, strip_internal_syntax
from sai.runtime.context import ContextAssembler
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession

ROOT = Path(__file__).resolve().parents[1]
HOME_CSS = ROOT / "ui" / "src" / "features" / "home" / "home.css"


def test_citation_mark_not_raised_superscript() -> None:
    css = HOME_CSS.read_text(encoding="utf-8")
    # Isolate the mark rule block.
    start = css.index(".sai-cite__mark {")
    end = css.index("}", start)
    block = css[start:end]
    assert "vertical-align: super" not in block
    assert "vertical-align: baseline" in block
    assert "line-height: inherit" in block


def test_zh_tw_style_discourages_habitual_em_dash() -> None:
    text = ZH_TW_PROSE_STYLE
    assert "——" in text or "em-dash" in text.lower() or "double-dash" in text.lower()
    assert "Prefer" in text or "prefer" in text.lower()
    assert "verbatim" in text.lower()
    assembled = ContextAssembler().assemble(
        SaiRequest(input="你好"), ConversationSession()
    )
    assert "PROSE (zh-TW)" in assembled.system
    assert "translated-English" in assembled.system or "translated-english" in assembled.system.lower()


def test_no_global_em_dash_rewriting_of_quotes() -> None:
    """Style is prompt-only — never rewrite user/source quotations in post-process."""
    quoted = (
        "來源說：「這不是失敗——而是神經系統在如實回報。」"
        "我的整理：這不是失敗，而是如實回報。[S1]"
    )
    catalog = [
        {
            "cite_id": "S1",
            "display_id": "1",
            "id": "1",
            "title": "範例",
            "snippet": "這不是失敗——而是神經系統在如實回報。",
            "source_type": "SOURCE",
        }
    ]
    text, citations, _ = finalize_citations(quoted, catalog)
    assert "這不是失敗——而是神經系統在如實回報。" in text
    assert citations[0]["snippet"] == "這不是失敗——而是神經系統在如實回報。"
    # strip_internal_syntax must also leave em dashes alone.
    assert "——" in strip_internal_syntax(quoted)


def test_i_have_adhd_skill_absent_from_repo() -> None:
    """Do not invent a dependency on a missing style skill."""
    hits = list(ROOT.rglob("*adhd*")) + list(ROOT.rglob("*i-have-adhd*"))
    # Generated docs bundles may mention unrelated text; only filenames.
    assert hits == []


def test_citation_mark_wraps_with_its_sentence() -> None:
    """A <button> is an atomic inline, and CSS always allows a line break on
    both sides of one, even after a no-break space. So measured in Chrome, a
    mark could land alone at the start of the next line, or [1][3] could be
    split. The mark is an inline span with button semantics, glued to the
    preceding text by U+2060 WORD JOINER; a space before it becomes a
    no-break space."""
    home = ROOT / "ui" / "src" / "features" / "home"
    cite = (home / "CitationMark.tsx").read_text(encoding="utf-8")
    assert "<button" not in cite
    assert 'role="button"' in cite and "tabIndex={0}" in cite
    assert "e.key === 'Enter' || e.key === ' '" in cite
    assert "injectCitationLinks" in (home / "MarkdownMessage.tsx").read_text(encoding="utf-8")
    md = (home / "citationText.ts").read_text(encoding="utf-8")
    assert r"`${sp ? '\u00a0' : ''}\u2060[${n}](#sai-cite-${n})`" in md
    # nowrap on the mark re-opened a break at its edge (measured): keep it off
    css = HOME_CSS.read_text(encoding="utf-8")
    block = css[css.index(".sai-cite__mark {"):]
    assert "white-space: nowrap" not in block[: block.index("}")]


@pytest.mark.skipif(
    shutil.which("node") is None or not (ROOT / "ui" / "node_modules" / "typescript").exists(),
    reason="node or ui/node_modules not available",
)
def test_citation_text_checks_pass() -> None:
    """Marker injection keeps code brackets (001.2) and the 001.1 glue."""
    out = subprocess.run(
        ["node", "scripts/check-citations.mjs"], cwd=ROOT / "ui", capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "citation text checks passed" in out.stdout
