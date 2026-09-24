"""REALUSE-CORR-001 — response integrity, Sai identity, source honesty.

Three defects found by actually using Sai, not by auditing it:

A. A long structured answer stopped mid-item and was presented as if it had
   finished. Two causes: the output budget was 512 tokens for every request,
   and `finish_reason` was discarded by every adapter, so a length
   termination was indistinguishable from a normal stop.

B. Sai referred to itself in the third person ("這違反 Sai 的基本承諾"),
   which reads as some other model talking *about* Sai.

C. Sai produced precise-looking citations — episode numbers, interview dates —
   for sources it had never retrieved, because nothing in the prompt tied
   precision to provenance.

Written to FAIL against the pre-fix code. Temp dirs and fake transports only:
nothing here touches real Sai data or calls a paid provider.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import pytest

from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS, ModelRequest, ModelResponse
from sai.paths import get_sai_root

REPO = Path(__file__).resolve().parent.parent
from sai.runtime.context import ContextAssembler
from sai.runtime.conversation import ConversationStore, MessageRole
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession

# =====================================================================
# A. RESPONSE INTEGRITY
# =====================================================================

LONG_ANSWER = "一、成交是唯一的職業技能\n" * 40


def _fake_chat_client(*, finish_reason: str, content: str = LONG_ANSWER,
                      usage: Optional[dict] = None):
    """A transport that returns one chat.completions body. No network."""
    captured: dict[str, Any] = {}

    class Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
                "usage": usage or {"prompt_tokens": 120, "completion_tokens": 512},
            }

        @property
        def text(self) -> str:
            return content

        def raise_for_status(self) -> None:
            return None

    class Client:
        def __init__(self, *a: Any, **kw: Any) -> None:
            pass

        def __enter__(self) -> "Client":
            return self

        def __exit__(self, *a: Any) -> bool:
            return False

        def post(self, url: str, headers=None, json=None, **kw: Any) -> Response:
            captured["url"] = url
            captured["payload"] = json
            return Response()

    return Client, captured


def _provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        name="local_openai_compatible", base_url="http://fake.invalid/v1",
        api_key="k", model="m",
    )


def test_a1_finish_reason_length_is_reported_as_truncated() -> None:
    """Contract: an answer cut off by the output budget is not a normal end.

    Counterexample: the adapter read only choices[0].message.content and threw
    finish_reason away, so a truncated answer reached the user looking exactly
    like a complete one.
    """
    client, _ = _fake_chat_client(finish_reason="length")
    response = _provider().generate("write five sections", http_client_factory=client)

    assert response.status == "ok", "a truncated answer is still an answer"
    assert response.finish_reason == "length"
    assert response.truncated is True, "length termination must be visible as truncation"


def test_a2_finish_reason_stop_is_complete() -> None:
    """Control: a normal completion must not be flagged."""
    client, _ = _fake_chat_client(finish_reason="stop", content="done")
    response = _provider().generate("hello", http_client_factory=client)

    assert response.finish_reason == "stop"
    assert response.truncated is False


def test_a3_unknown_or_missing_finish_reason_is_not_treated_as_truncated() -> None:
    """A provider that omits the field must not make everything look broken."""
    client, _ = _fake_chat_client(finish_reason=None, content="done")
    response = _provider().generate("hello", http_client_factory=client)
    assert response.truncated is False


def test_a4_default_output_budget_is_large_enough_for_a_structured_answer() -> None:
    """Contract: the default budget must fit the answers people actually ask for.

    512 tokens cannot hold a five-section answer — the real report was an
    answer that stopped inside item one.
    """
    assert DEFAULT_MAX_OUTPUT_TOKENS >= 2048, (
        f"default output budget {DEFAULT_MAX_OUTPUT_TOKENS} is too small for a "
        "multi-section answer")
    # Conservative, not enormous: must stay inside ordinary provider limits.
    assert DEFAULT_MAX_OUTPUT_TOKENS <= 8192


def test_a5_core_sends_the_default_budget_when_the_caller_names_none() -> None:
    """The UI sends no max_tokens, so the runtime default IS the real budget."""
    import sai.runtime.core as core_mod
    source = Path(core_mod.__file__).read_text(encoding="utf-8")
    assert "DEFAULT_MAX_OUTPUT_TOKENS" in source, (
        "core must use the shared budget constant, not a local magic number")
    assert "or 512" not in source, "the 512-token budget must be gone"


def test_a6_max_tokens_still_reaches_the_provider_payload() -> None:
    """Retained from AUDIT-CORR-001 F12."""
    client, captured = _fake_chat_client(finish_reason="stop", content="ok")
    _provider().generate("hi", system="SYS", max_tokens=4096, http_client_factory=client)
    assert captured["payload"]["max_tokens"] == 4096
    assert {"role": "system", "content": "SYS"} in captured["payload"]["messages"]


def test_a7_a_long_assistant_message_persists_and_reloads_intact(tmp_path: Path) -> None:
    """Storage must not be the thing clipping long answers."""
    big = "壹貳參肆伍" * 4000  # 20k chars, well past any plausible answer
    store = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    thread = store.create_thread(workspace_id=DEFAULT_WORKSPACE_ID, title="long")
    store.append_message(thread_id=thread.id, role=MessageRole.ASSISTANT.value,
                         content=big, workspace_id=DEFAULT_WORKSPACE_ID)

    reloaded = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    messages = reloaded.list_messages(thread.id, workspace_id=DEFAULT_WORKSPACE_ID)
    assert len(messages) == 1
    assert messages[0].content == big, "long assistant content was clipped by storage"


def test_a8_truncation_survives_into_the_runtime_response() -> None:
    """The fact has to reach the caller, not just the adapter."""
    from sai.models.routing import ModelRouter
    from sai.runtime.core import SaiCore
    from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore
    from sai.runtime.integrity import RunIntegrityStore

    class TruncatingProvider:
        name, model = "mock", "truncating-fake"

        def available(self) -> bool:
            return True

        def configured(self) -> bool:
            return True

        def generate_request(self, request: ModelRequest, **kw: Any) -> ModelResponse:
            return ModelResponse(
                text="一、第一項…", provider="mock", model=self.model, status="ok",
                finish_reason="length", truncated=True,
                usage={"completion_tokens": 4096},
            )

    router = ModelRouter()
    router.providers = {"mock": TruncatingProvider()}  # type: ignore[assignment]
    router.config = {"privacy_preference": {"balanced": {"allow": ["mock"]}},
                     "latency_preference": {}, "routing": {}}
    core = SaiCore(
        router=router, prefer_mock=True, development_mode=True,
        events=RuntimeEventPublisher(store=RuntimeEventStore(persist=False),
                                     integrity_store=RunIntegrityStore(persist=False),
                                     persist=False),
        conversations=ConversationStore(persist=False),
    )
    response = core.handle(SaiRequest(input="整理五項精華"))

    meta = response.metadata or {}
    assert meta.get("truncated") is True, f"runtime lost the truncation flag: {meta}"
    assert meta.get("finish_reason") == "length"
    assert any("長度" in w or "truncat" in w.lower() for w in response.warnings), (
        f"the user-facing response carries no truncation warning: {response.warnings}")


# =====================================================================
# B. SAI IDENTITY
# =====================================================================


def _assembled_system(**kwargs: Any) -> str:
    assembler = ContextAssembler(**kwargs)
    return assembler.assemble(SaiRequest(input="你是誰？"), ConversationSession()).system


def test_b1_identity_is_sai_in_the_second_person() -> None:
    system = _assembled_system()
    assert "You are Sai" in system


def test_b2_the_underlying_model_is_not_the_identity() -> None:
    """Counterexample: asked "你是 Qwen 嗎?", the model answered as the provider.

    The model is a replaceable engine; nothing told it so.
    """
    system = _assembled_system().lower()
    assert "not" in system and "identity" in system, "no provider-identity rule present"
    for engine in ("gpt", "qwen", "claude"):
        assert engine in system, f"the prompt never names {engine} as a replaceable engine"


def test_b3_direct_conversation_uses_the_first_person() -> None:
    """Counterexample: "這違反 Sai 的基本承諾" — Sai talking about Sai."""
    system = _assembled_system()
    assert "first person" in system.lower()
    assert "我" in system, "the first-person rule should be unambiguous in Chinese too"
    assert "third person" in system.lower(), "the rule must name what to avoid"


def test_b4_architecture_discussion_may_still_say_sai() -> None:
    """The rule must not ban "SaiCore holds a bounded session"."""
    system = _assembled_system().lower()
    assert "architecture" in system, "no exception for discussing Sai as a system object"


# =====================================================================
# C. GROUNDING / SOURCE HONESTY
# =====================================================================


def test_c1_without_retrieved_sources_precision_is_forbidden() -> None:
    """Contract: precision requires provenance.

    Counterexample: "The Cardone Zone #789", "CNBC 2024.02" — produced with
    no retrieval of any kind behind them.
    """
    system = _assembled_system().lower()
    assert "provenance" in system, "the precision-requires-provenance rule is missing"
    assert "do not" in system
    # It must name the specific fabrications that actually happened.
    for forbidden in ("episode", "date"):
        assert forbidden in system, f"the rule never mentions inventing a specific {forbidden}"


def test_c2_no_external_research_capability_is_stated() -> None:
    """Sai has no browser or search. It must not imply otherwise."""
    system = _assembled_system().lower()
    assert "search" in system or "browse" in system
    assert "cannot" in system or "no ability" in system or "do not have" in system


def test_c3_grounding_rule_does_not_ban_attribution_outright() -> None:
    """Banning all dates and publication names would be the wrong fix."""
    system = _assembled_system().lower()
    assert "when" in system, "the rule must be conditional, not an outright ban"
    assert "retrieved" in system, "grounded attribution must remain permitted"


def test_c4_exhaustive_requests_must_be_qualified() -> None:
    """"整理所有文章" cannot be answered as if everything was scanned."""
    system = _assembled_system().lower()
    assert "exhaustive" in system or "complete coverage" in system or "all " in system


def test_c5_the_prompt_knows_whether_sources_were_actually_retrieved(tmp_path: Path) -> None:
    """The instruction must be able to reflect the run's real provenance.

    assemble() already computes knowledge_used / knowledge_basis / memory_used,
    so the honest version of this rule needs no new machinery.
    """
    assembler = ContextAssembler()
    assembled = assembler.assemble(SaiRequest(input="Grant Cardone 的精華"), ConversationSession())
    assert assembled.knowledge_used == [], "no knowledge store wired, so nothing was retrieved"
    # With nothing retrieved, the prompt must say so rather than stay silent.
    assert "no sources were retrieved" in assembled.system.lower(), (
        "the prompt does not state that this run retrieved nothing")


# =====================================================================
# D. RESPONSE RENDERING — literal <br> in model output
# =====================================================================

_BREAK_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const ts = require(process.argv[2]);

const js = ts.transpileModule(fs.readFileSync(process.argv[3], 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const out = path.join(process.argv[4], 'breaks.cjs');
fs.writeFileSync(out, js, 'utf8');
const { remarkLiteralBreaks } = require(out);

const failures = [];
const check = (name, ok, detail) => {
  if (!ok) failures.push(name + (detail !== undefined ? '  -- ' + detail : ''));
};
const run = (tree) => { remarkLiteralBreaks()(tree); return tree; };
const types = (n) => (n.children || []).map((c) => c.type);

// A table cell is where this actually happens: GFM cells cannot hold a
// newline, so models write <br>, and remark makes it an `html` node.
{
  const cell = { type: 'tableCell', children: [
    { type: 'text', value: '放大行動總量。' },
    { type: 'html', value: '<br>' },
    { type: 'text', value: '→ 行動本身即篩選器。' },
  ]};
  run(cell);
  check('D table cell <br> becomes a break node',
    JSON.stringify(types(cell)) === JSON.stringify(['text', 'break', 'text']),
    JSON.stringify(types(cell)));
  check('D surrounding text is preserved',
    cell.children[0].value === '放大行動總量。' && cell.children[2].value === '→ 行動本身即篩選器。');
}

// Variants models actually emit.
for (const raw of ['<br>', '<br/>', '<br />', '<BR>', '<br  />']) {
  const n = { type: 'paragraph', children: [{ type: 'html', value: raw }] };
  run(n);
  check('D variant ' + raw + ' converted', types(n)[0] === 'break', JSON.stringify(types(n)));
}

// SECURITY: nothing else may be converted. Any other markup stays an inert
// html node, which react-markdown renders as plain text.
for (const hostile of ['<script>alert(1)</script>', '<img src=x onerror=alert(1)>',
                       '<div>', '<a href="javascript:alert(1)">x</a>', '<br onload=alert(1)>']) {
  const n = { type: 'paragraph', children: [{ type: 'html', value: hostile }] };
  run(n);
  check('D NOT converted: ' + hostile,
    types(n)[0] === 'html' && n.children[0].value === hostile, JSON.stringify(types(n)));
}

// A <br> inside code must survive — someone asking about HTML needs to see it.
{
  const n = { type: 'root', children: [
    { type: 'code', value: '<p>a<br>b</p>', lang: 'html' },
    { type: 'paragraph', children: [{ type: 'inlineCode', value: '<br>' }] },
  ]};
  run(n);
  check('D fenced code untouched', n.children[0].value === '<p>a<br>b</p>', n.children[0].value);
  check('D inline code untouched', n.children[1].children[0].value === '<br>');
}

// Prose that merely contains the characters is still handled, and text with
// no break at all is passed through unchanged.
{
  const n = { type: 'paragraph', children: [{ type: 'text', value: 'a<br>b' }] };
  run(n);
  check('D inline text <br> split',
    JSON.stringify(types(n)) === JSON.stringify(['text', 'break', 'text']), JSON.stringify(types(n)));

  const plain = { type: 'paragraph', children: [{ type: 'text', value: 'nothing here' }] };
  run(plain);
  check('D plain text unchanged',
    plain.children.length === 1 && plain.children[0].value === 'nothing here');
}

if (failures.length) {
  console.log('FAILURES:\n  ' + failures.join('\n  '));
  process.exit(1);
}
console.log('ok');
"""


def test_d1_literal_br_becomes_a_line_break_without_enabling_raw_html(tmp_path: Path) -> None:
    """Contract: a model's `<br>` renders as a break, and nothing else renders.

    Counterexample: an answer containing a comparison table showed the literal
    text "<br>" mid-sentence, because raw HTML is disabled (correctly) and
    remark had parsed the tag into an `html` node printed verbatim.
    """
    import subprocess
    import textwrap

    ui = REPO / "ui"  # repo files, not the (sandboxed) data root
    typescript = ui / "node_modules" / "typescript" / "lib" / "typescript.js"
    if not typescript.is_file():
        pytest.skip("ui/node_modules/typescript is not installed")
    module = ui / "src" / "features" / "home" / "markdownBreaks.ts"
    assert module.is_file(), f"the break plugin must be its own pure module: {module}"

    # Must not collide with the module the harness writes out.
    harness = tmp_path / "break_harness.cjs"
    harness.write_text(textwrap.dedent(_BREAK_HARNESS), encoding="utf-8")
    result = subprocess.run(
        ["node", str(harness), str(typescript), str(module), str(tmp_path)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, f"\n{result.stdout}\n{result.stderr}"


def test_d2_raw_html_is_still_disabled_in_the_renderer() -> None:
    """The fix must not have quietly enabled rehype-raw."""
    source = (REPO / "ui" / "src" / "features" / "home" / "MarkdownMessage.tsx").read_text(
        encoding="utf-8")
    # The comment explaining that raw HTML is off legitimately says the word,
    # so assert on the import and the plugin list rather than the mention.
    assert "from 'rehype-raw'" not in source, "rehype-raw must not be imported"
    assert "rehypeRaw" not in source.replace("no rehype-raw", ""), (
        "raw HTML must stay disabled — the <br> fix works on the AST instead")
    assert "rehypePlugins" not in source, "no rehype plugin chain should be needed"
    assert "remarkLiteralBreaks" in source, "the renderer must use the tested plugin"
