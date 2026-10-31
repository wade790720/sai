"""RUNTIME-CHAT-001.2 — citation scope is the assistant message / current turn.

Root cause found in the audit: earlier answers went back into the prompt with
their display markers ("ASSISTANT: …[1]"), the model copied "[1]", and the
finalizer accepted a bare [n] by binding it to whatever THIS turn's source n
was — a stale marker silently became a citation of a different source (or
stayed as literal text when the turn had none). Now only this turn's [S#] ids
can cite; bare [n] from the model is removed; history is shown without
markers and with a note that those sources are not available now.

Isolated stores (TEST-ISOLATION-001); the answer model is the mock with its
text set per turn, so "what the model wrote" is controlled exactly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.runtime.citations import code_spans, finalize_citations, strip_display_markers, strip_internal_syntax
from sai.runtime.context import EPISTEMIC_CONTRACT, GROUNDING_READ_NOW, GROUNDING_WITH_SOURCES
from sai.runtime.conversation import ConversationStore
from sai.runtime.read_now import READ, ReadSource, catalog_entries
from sai.runtime.schema import SaiRequest
from tests.isolation import FakeVision, isolated_core
from tests.test_runtime_chat_003b import PAGES, make_pdf, up
from tests.test_runtime_chat_003c import image


class Turns:
    """Drive real turns (core.chat, persisted) with the model's text scripted."""

    def __init__(self, tmp_path: Path, monkeypatch, vision: Optional[FakeVision] = None) -> None:
        self.core = isolated_core(tmp_path, vision=vision)
        self.core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conversations")
        self.tmp = tmp_path
        self.prompts: list[str] = []
        self.answer = ""
        self.first = True
        real = self.core.router.generate_request

        def scripted(request, **kw):
            resp = real(request, **kw)
            if self.first:  # the answer call; later calls are post-turn cognition
                self.first = False
                self.prompts.append(f"{request.system or ''}\n{request.prompt}")
                resp.text = self.answer
            return resp

        monkeypatch.setattr(self.core.router, "generate_request", scripted)
        self.thread: Optional[str] = None

    def send(self, text: str, answer: str, recs: tuple = (), key: Optional[str] = None):
        self.answer = answer
        self.first = True
        meta: dict[str, Any] = {"attachments": [r.summary() for r in recs]} if recs else {}
        if recs and self.core.attachments.vision is not None:
            meta["vision_consent"] = self.core.attachments.vision.eligible()
        resp, thread = self.core.chat(SaiRequest(input=text, metadata=meta), thread_id=self.thread,
                                      client_turn_id=key, attachment_records=list(recs) or None)
        self.thread = thread["id"]
        return resp


def cites(resp) -> list[dict]:
    return list(resp.metadata.get("citations") or [])


# -- 1, 8, 12, 27: a follow-up without a source cannot cite ----------------------------------


def test_1_8_12_follow_up_without_source_has_no_valid_citation(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    plan = up(t.core.attachments, make_pdf(PAGES), "plan.pdf")
    first = t.send("預算多少？", "預算是 486 萬元。[S1]", (plan,))
    assert [c["attachment_id"] for c in cites(first)] == [plan.attachment_id] and "[1]" in first.text
    second = t.send("那這代表什麼？", "這代表預算偏高 [1]，而且 [2] 也提過。")  # copied stale markers
    assert cites(second) == []
    assert "[1]" not in second.text and "[2]" not in second.text
    assert "這代表預算偏高，而且 也提過" in second.text.replace("  ", " ") or "預算偏高" in second.text
    # 12: the follow-up's prompt carried no file and no old marker
    prompt = t.prompts[-1]
    assert "ATTACHED FILES" not in prompt and "486 萬元。[1]" not in prompt and "486 萬元。" in prompt
    assert "sources are NOT available to you now" in prompt


def test_stale_marker_never_binds_to_a_different_current_source(tmp_path, monkeypatch):
    # the real hazard: turn 2 HAS a source 1 — a copied [1] used to cite it
    t = Turns(tmp_path, monkeypatch)
    a = up(t.core.attachments, b"Alpha notes: the launch is in March.", "alpha.txt")
    b = up(t.core.attachments, b"Beta notes: the budget is small.", "beta.txt")
    t.send("launch?", "It launches in March. [S1]", (a,))
    second = t.send("budget?", "As I said before [1], the budget is small. [S1]", (b,))
    assert [c["attachment_id"] for c in cites(second)] == [b.attachment_id]
    assert second.text.count("[1]") == 1  # only the one the model tied to THIS turn's S1


# -- 2, 11: explicit reacquisition cites again, freshly numbered -----------------------------


def test_2_11_explicit_reattach_registers_the_source_again(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    plan = up(t.core.attachments, make_pdf(PAGES), "plan.pdf")
    t.send("預算？", "486 萬元。[S1]", (plan,))
    t.send("那代表什麼？", "偏高。")
    third = t.send("再看一次附件：預算？", "再讀一次：486 萬元。[S1]", (plan,))  # 003D 「再附加」
    c = cites(third)
    assert len(c) == 1 and c[0]["attachment_id"] == plan.attachment_id and c[0]["display_id"] == "1"
    assert "ATTACHED FILES" in t.prompts[-1]


# -- 3, 4, 28, 29: markers the current catalog does not define --------------------------------


CATALOG = [
    {"cite_id": "S1", "display_id": "1", "source_type": "SOURCE", "title": "A", "url": "https://a.example/x"},
    {"cite_id": "S2", "display_id": "2", "source_type": "SOURCE", "title": "B", "url": None},
]


def test_3_unknown_markers_are_neutralized():
    text, used, rejected = finalize_citations("一個說法 [7]。另一個 [S7]。有根據的 [S1]。", CATALOG)
    assert "[7]" not in text and "S7" not in text and [c["cite_id"] for c in used] == ["S1"]
    assert "[7]" in rejected and "S7" in rejected


def test_4_full_width_internal_markers_never_leak():
    text, used, _ = finalize_citations("卡片【S1】，同樣［S2］，捏造【S9】。", CATALOG)
    assert "S1" not in text and "S2" not in text and "S9" not in text and "【" not in text
    assert [c["cite_id"] for c in used] == ["S1", "S2"] and "[1]" in text and "[2]" in text


@pytest.mark.parametrize("raw", ["[S]", "[S1", "S1]", "[]", "[0]", "[999]", "【S】", "[S-1]", "[[S1]]", "[S01]",
                                 "[S1][S1][S1]", "[S99999999999999999999]"])
def test_28_malformed_syntax_never_crashes_or_goes_out_of_range(raw):
    text, used, _ = finalize_citations(f"x {raw} y", CATALOG)
    assert all(c["cite_id"] in ("S1", "S2") for c in used)
    assert "[0]" not in text and "[999]" not in text


def test_29_code_and_years_keep_their_brackets():
    raw = "年份 [2024] 很重要。\n```python\narr[1] = x[2]\n```\n用 `a[1]` 取值，並引用 [S1]。舊的 [1] 不算。"
    text, used, _ = finalize_citations(raw, CATALOG)
    assert "[2024]" in text and "arr[1] = x[2]" in text and "`a[1]`" in text
    assert text.count("[1]") == 3  # arr[1] and a[1] in code + the one S1 became
    assert "[1] 不算" not in text and "舊的 不算" in text  # the stale [1] is gone
    assert [c["cite_id"] for c in used] == ["S1"]


CODE_CASES = json.loads((Path(__file__).parent / "fixtures" / "code_spans.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CODE_CASES, ids=[c["name"] for c in CODE_CASES])
def test_code_regions_match_the_shared_fixture(case):
    """One code definition for runtime and UI (ui/scripts/check-citations.mjs reads the same file)."""
    text = case["text"]
    assert [text[s:e] for s, e in code_spans(text)] == case["code"]
    # every code region survives finalize_citations byte for byte
    shown, _, _ = finalize_citations(text, CATALOG)
    at = 0
    for code in case["code"]:
        at = shown.index(code, at) + len(code)


CLEANUP_CASES = json.loads((Path(__file__).parent / "fixtures" / "code_spans.json").read_text(encoding="utf-8"))["after_cleanup"]


@pytest.mark.parametrize("case", CLEANUP_CASES, ids=[c["name"] for c in CLEANUP_CASES])
def test_removing_a_leak_never_creates_code(case):
    """Verifier round 2: a leak at a line start + 4 spaces turned the line into code."""
    shown, _, _ = finalize_citations(case["text"], CATALOG)
    assert [shown[s:e] for s, e in code_spans(shown)] == case["code"]
    # verifier round 3: a leak of any length is stripped (no length cap)
    for leak in case.get("absent", []) + case.get("runtime_absent", []):
        assert leak not in shown, leak


def _pathological(n: int = 200_000) -> dict[str, str]:
    return {
        "distinct unmatched tick runs": "".join("`" * k + "a" for k in range(1, int((2 * n) ** 0.5) + 2)),
        "marks on one line": "[1]" * (n // 3),
        "repeated list markers": "1. " * (n // 3) + "`x[1]`",
        "repeated bullet markers": "- " * (n // 2) + "`x[1]`",  # PR #5 review: per-marker thematic-break scan
        "mixed bullet markers": "- * " * (n // 4) + "`x[1]`",
        "space run": " " * n + "x",
        "unclosed tick per line": "`a\n" * (n // 3),
        "fences": "```\n" * (n // 4),
        "quoted lines": "> a [1]\n" * (n // 8),
        "line-start leaks": "[SOURCE | x]    y\n" * (n // 18),
        "unclosed leaks": "[SOURCE | x " * (n // 12),
        "unclosed leaks holding [1]": "[SOURCE | a [1] " * (n // 16),
        "one closer after many openers": "[SOURCE | a " * (n // 12) + "]",
        "unclosed leaks with inner opens, one closer": "[SOURCE | a [x " * (n // 15) + "]",
    }


@pytest.mark.serial
@pytest.mark.slow
@pytest.mark.parametrize("name", list(_pathological()))
def test_scanner_and_cleanup_are_linear(name):
    """Verifier round 2: 80 KB took 5 s. RC2: a fixed wall-clock bound flaked
    under full-suite load and, loosened, missed a real quadratic (base: 2.96 s
    at 200 KB). So compare growth instead: 4x the input must cost well under
    the 16x a quadratic scan costs (best of 3 runs each, which damps load)."""
    import time

    def best(fn, text):
        runs = []
        for _ in range(3):
            t0 = time.perf_counter()
            fn(text)
            runs.append(time.perf_counter() - t0)
        return min(runs)

    small, large = _pathological(50_000)[name], _pathological(200_000)[name]
    assert len(large) >= 190_000 and len(large) >= 3.5 * len(small)
    for label, fn in (("code_spans", code_spans), ("finalize_citations", lambda t: finalize_citations(t, CATALOG))):
        t_small, t_large = best(fn, small), best(fn, large)
        ratio = t_large / max(t_small, 1e-3)  # sub-millisecond runs are noise, not growth
        assert ratio < 9.0, f"{label}: {t_small:.3f}s -> {t_large:.3f}s (x{ratio:.1f})"
        assert t_large < 20.0, f"{label} {t_large:.2f}s"  # backstop only


def test_list_quote_indent_lines_terminate():
    """RC2 review D1: these looped forever in code_spans (runtime and UI)."""
    import threading

    for text in ["- >     code [1]", "- >	x [1]", "1. >	quote [1]", "* >	- a [1]", "- >		deep [1]"]:
        done: list[object] = []
        worker = threading.Thread(target=lambda: done.append((code_spans(text), finalize_citations(text, CATALOG))),
                                  daemon=True)
        worker.start()
        worker.join(5)
        assert done, f"did not terminate: {text!r}"


@pytest.mark.serial
@pytest.mark.slow
def test_one_megabyte_of_inline_spans_does_not_fail():
    """RC1: the TS scanner threw RangeError at ~125k inline spans (push(...x)).
    Same input on the runtime: 1 MB, 250k spans, and the result is the whole text.

    TEST-TIMING-FLAKY-001: the old wall-clock caps (2.5s / 10s) failed when the
    machine was busy, including on the baseline. Loosening those caps is how a
    real quadratic was missed before. The bound that stays is the one in
    test_scanner_and_cleanup_are_linear: 4x the input must cost under 9x.
    Best of 3 damps load. No absolute second cap."""
    import time

    def best(fn, text):
        runs = []
        value = None
        for _ in range(3):
            t0 = time.perf_counter()
            value = fn(text)
            runs.append(time.perf_counter() - t0)
        return min(runs), value

    small, large = "`a` " * 62_500, "`a` " * 250_000
    assert len(large) == 1_000_000 and len(large) >= 3.5 * len(small)
    measured = {}
    for label, fn in (
        ("code_spans", code_spans),
        ("finalize_citations", lambda t: finalize_citations(t, CATALOG)),
    ):
        t_small, _ = best(fn, small)
        t_large, value = best(fn, large)
        ratio = t_large / max(t_small, 1e-3)
        assert ratio < 9.0, f"{label}: {t_small:.3f}s -> {t_large:.3f}s (x{ratio:.1f})"
        measured[label] = value
    spans = measured["code_spans"]
    shown = measured["finalize_citations"][0]
    assert len(spans) == 250_000 and shown == large.strip()


def test_internal_syntax_cleanup_never_touches_code():
    """Verifier D1: strip_internal_syntax rewrote code in every answer."""
    raw = "```python\nfor s in segs:\n    print(segment.start, source_ref::x)\n```"
    assert finalize_citations(raw, [])[0] == raw
    assert strip_internal_syntax("    x  =  segment.a\n\n後 segment.b") == "    x  =  segment.a\n\n後"
    assert strip_internal_syntax("`[SOURCE | x]` 與 [SOURCE | y]") == "`[SOURCE | x]` 與"
    # nested-list indent in prose is kept; only a removal's own double space collapses
    assert strip_internal_syntax("- a\n    - b [SOURCE | t]  c") == "- a\n    - b c"


def test_markdown_links_and_footnote_definitions_are_not_markers():
    text, used, _ = finalize_citations("見 [1](https://a.example) 與\n[1]: note", CATALOG)
    assert "[1](https://a.example)" in text and "[1]: note" in text and used == []


# -- 5, 6: deterministic numbering ------------------------------------------------------------


def test_5_6_two_sources_number_in_attachment_order(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    a = up(t.core.attachments, b"Alpha: launch in March.", "alpha.txt")
    b = up(t.core.attachments, b"Beta: budget is small.", "beta.txt")
    resp = t.send("both?", "Small budget [S2], March launch [S1].", (a, b))
    by = {c["display_id"]: c["attachment_id"] for c in cites(resp)}
    assert by == {"1": a.attachment_id, "2": b.attachment_id}
    assert resp.text.index("[2]") < resp.text.index("[1]")  # the model's order, the catalog's numbers


# -- 7, 25: history keeps each message's own catalog ------------------------------------------


def test_7_25_earlier_message_keeps_its_citations_after_reload(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    plan = up(t.core.attachments, make_pdf(PAGES), "plan.pdf")
    first = t.send("預算？", "486 萬元。[S1]", (plan,))
    t.send("那代表什麼？", "偏高 [1]。")
    reloaded = ConversationStore(persist=True, persist_dir=tmp_path / "conversations")
    msgs = [m for m in reloaded.list_messages(t.thread) if m.role == "ASSISTANT"]
    assert [c["attachment_id"] for c in msgs[0].metadata["citations"]] == [plan.attachment_id]
    assert msgs[0].metadata["citations"] == cites(first)
    assert msgs[1].metadata["citations"] == []


# -- 9, 10, 26: durable replay vs a new turn ---------------------------------------------------


def test_9_10_26_same_key_replays_catalog_new_key_starts_empty(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    plan = up(t.core.attachments, make_pdf(PAGES), "plan.pdf")
    first = t.send("預算？", "486 萬元。[S1]", (plan,), key="ctid-cite-0001")
    calls = len(t.prompts)
    replay = t.send("預算？", "SHOULD NOT BE USED [S1]", (plan,), key="ctid-cite-0001")
    assert replay.metadata["turn"]["replayed"] and len(t.prompts) == calls
    assert replay.text == first.text and cites(replay) == cites(first)
    follow = t.send("那代表什麼？", "偏高 [1]。", key="ctid-cite-0002")
    assert not follow.metadata["turn"]["replayed"] and cites(follow) == []


# -- 13, 14, 30: urls and serialization -------------------------------------------------------


def test_13_14_30_local_attachment_has_no_url_web_source_keeps_its_link(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    plan = up(t.core.attachments, make_pdf(PAGES), "plan.pdf")
    c = cites(t.send("預算？", "486 萬元。[S1]", (plan,)))[0]
    assert c["url"] is None
    blob = json.dumps(c, ensure_ascii=False)
    assert str(tmp_path) not in blob and "\\\\" not in blob and ":\\" not in blob
    web = ReadSource(url="https://en.wikipedia.org/wiki/Taipei", kind="web", status=READ, host="en.wikipedia.org",
                     ref="web:en.wikipedia.org/wiki/Taipei", title="Taipei", text="Taipei is the capital.")
    text, used, _ = finalize_citations("台北是首都。[S1]", catalog_entries([web]))
    assert used[0]["url"] == "https://en.wikipedia.org/wiki/Taipei" and "[1]" in text


# -- 15-19: citation never upgrades authority -------------------------------------------------


def test_15_16_image_citations_stay_model_derived(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch, vision=FakeVision())
    shot = up(t.core.attachments, image(), "shot.png")
    resp = t.send("圖上寫什麼？", "模型辨識出「範例文字 42」[S1]，看起來是一張白底截圖 [S2]。", (shot,))
    reps = {c["representation"]: c for c in cites(resp)}
    assert set(reps) == {"ocr", "vision_description"}
    for c in reps.values():
        assert c["authority"] == "MODEL_DERIVED" and c["verification_state"] != "VERIFIED"
    assert reps["ocr"]["source_label"] == "模型文字辨識"
    assert reps["vision_description"]["source_label"] == "模型視覺解析"
    follow = t.send("那張圖呢？", "如前所述 [1][2]。")  # 24 + D: no stale image citation
    assert cites(follow) == [] and "[1]" not in follow.text


def test_17_18_19_authority_labels_come_from_metadata_not_from_being_cited():
    def entry(authority: str) -> dict:
        s = ReadSource(url="https://example.org/a", kind="web", status=READ, host="example.org", ref="web:a",
                       title="A", text="text", authority=authority)
        return catalog_entries([s])[0]

    web, user, platform = entry("UNKNOWN"), entry("USER_SUPPLIED"), entry("PLATFORM_VERIFIED")
    assert web["source_label"] == "未驗證來源" and web["verification_state"] != "VERIFIED"
    assert user["source_label"] == "使用者提供"
    assert platform["source_label"] == "已驗證來源"  # only because the metadata says so
    for e in (web, user):
        _, used, _ = finalize_citations("說法。[S1]", [e])
        assert used[0]["verification_state"] == e["verification_state"]  # citing changes nothing


def test_prompt_contract_forbids_citation_as_verification():
    for block in (EPISTEMIC_CONTRACT, GROUNDING_WITH_SOURCES, GROUNDING_READ_NOW):
        assert "可查證的史實" in block and "never makes it" in block


def test_history_is_shown_without_markers_but_code_kept():
    assert strip_display_markers("預算偏高 [1]。`a[1]` 與 [2024] 保留") == "預算偏高。`a[1]` 與 [2024] 保留"


# -- reacquisition must be explicit AND honest (found in the live smoke) ----------------------


@pytest.mark.parametrize("text", ["請重新讀取 https://en.wikipedia.org/wiki/Taipei_101 ，並根據這一頁回答",
                                  "再讀一次 https://x.org/a", "reread https://x.org/a"])
def test_explicit_rereading_is_a_read_request(text):
    from sai.runtime.read_now import detect_read_intent

    assert detect_read_intent(text).should_read


def test_a_link_only_mentioned_is_named_as_not_read(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    t.send("我昨天看到 https://example.org/a 覺得很有趣", "好。")
    assert "LINKS MENTIONED BUT NOT READ THIS TURN: https://example.org/a" in t.prompts[-1]


def test_thematic_suffix_table_matches_the_regex():
    """PR #5 review: the one-pass table replaces a per-marker _THEMATIC_RE scan.
    Exhaustive over a small alphabet: same answer at every offset."""
    import itertools

    from sai.runtime.citations import _THEMATIC_RE, _thematic_suffixes

    for n in range(7):
        for chars in itertools.product(" 	-*_x", repeat=n):
            raw = "".join(chars)
            ok = _thematic_suffixes(raw)
            assert [bool(_THEMATIC_RE.fullmatch(raw, i)) for i in range(n + 1)] == ok[: n + 1], repr(raw)
