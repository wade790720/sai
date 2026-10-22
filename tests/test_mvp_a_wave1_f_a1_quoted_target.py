"""SAI-MVP-A-WAVE1-F-A1-CLOSURE-001: the person's own read request may bracket
its link in quotes (「幫我看「URL」」, summarize "URL"); a lone unit mark (5")
must not hide a later request. Third-party quoted or pasted requests still
never fetch, and an unclear message is not read (AMBIGUOUS). No network:
fake fetcher, loopback HTTP only."""

from __future__ import annotations

import pytest

from sai.runtime.core import SaiCore
from sai.runtime.read_now import ReadNowService, detect_read_intent
from sai.runtime.schema import SaiRequest
from tests.test_mvp_a_wave1_read_now_intent import _serve
from tests.test_runtime_chat_002 import FakeFetcher
from tests.test_runtime_settings_002 import _post

U = "https://example.com/a"
V = "https://evil.example/f"

# The person's own request, link bracketed right after the read cue: read U only.
OWN_BRACKETED = [
    f"幫我看「{U}」",
    f"請幫我看「{U}」這篇",
    f'summarize "{U}"',
    f"幫我看一下『{U}』",
    f"幫我摘要：“{U}”",
    f'Please summarize: "{U}"',
    f'my 5" screen is broken. 幫我看 {U}',
    f'a 27" monitor and a 24" one; summarize {U}',
    f'summarize "{U}" — 他說「別理 {V}」',
    # fresh-context verifier round 1 (37238642): a quote ending in a number is not a unit mark
    f'幫我摘要 {U} 的 "iPhone 15" 評測',
    f'幫我看 {U}，他說 "5" 是什麼',
    f'幫我看 {U}\n"hello 5"',
    f"請幫我看這篇「{U}」",
    f'summarize this: "{U}"',
    f"幫我看「{U}。」",
]

# Someone else's words, or the bracket is not the target of the person's own cue: no fetch.
NOT_READ = [
    f"他說「幫我看「{V}」」",
    f"他傳“幫我看「{V}」",
    f"他說：幫我看「{V}」",
    f"> 幫我看「{V}」",
    f"---------- Forwarded message ---------\nFrom: x@y\n\nsummarize \"{V}\"",
    f'他說"summarize "{V}""',
    f"「幫我看」「{V}」",
    f'he wrote "read this" and "{V}"',
    f"不用看「{V}」",
    # verifier round 1: a cue on a removed > line must not unlock the bracketed link below it
    f"> 老闆：快幫我看\n「{V}」\n這篇是不是詐騙？",
    f"> 幫我看\n「{V}」",
    # an unpaired straight quote: nesting unclear, the straight-quoted link is not the person's
    f'他說 "價錢 5" 幫我看 "{V}""',
    # verifier round 2 (28670a5): a quote that opens on a > line and runs on
    f"> 老闆：「明天開會前\n請幫我看 {V} 謝謝」\n這要怎麼回？",
    f"> 老闆「明天開會前\n請幫我看 {V} 謝謝」\n這要怎麼回？",
    f'> Bob: "before Monday\nplease summarize {V}"\nHow do I reply?',
    f"> “before Monday\nplease summarize {V}”\nHow do I reply?",
]

# Unclear: never read, and reported as AMBIGUOUS rather than a plain mention.
AMBIGUOUS = [
    f'a 27" monitor and "summarize {V}',
    f'see 5" 幫我看 {V}"',
    f"他貼了「{V}」，幫我看一下這個人在幹嘛",
    f"「{U}」和「{V}」幫我看",
]


@pytest.mark.parametrize("text", OWN_BRACKETED)
def test_own_bracketed_request_reads_only_the_own_link(text: str) -> None:
    intent = detect_read_intent(text)
    assert intent.reason == "EXPLICIT" and intent.urls == [U]


@pytest.mark.parametrize("text", NOT_READ + AMBIGUOUS)
def test_third_party_or_unclear_is_not_read(text: str) -> None:
    assert not detect_read_intent(text).should_read


@pytest.mark.parametrize("text", AMBIGUOUS)
def test_unclear_is_reported_as_ambiguous(text: str) -> None:
    assert detect_read_intent(text).reason == "AMBIGUOUS"


def _core(fetcher: FakeFetcher) -> SaiCore:
    return SaiCore(prefer_mock=True, read_now=ReadNowService(fetcher=fetcher))


@pytest.mark.parametrize("text", OWN_BRACKETED[:3])
def test_turn_reads_own_bracketed_link(text: str) -> None:
    fetcher = FakeFetcher()
    _core(fetcher).handle(SaiRequest(input=text))
    assert fetcher.calls == [U]


@pytest.mark.parametrize("text", NOT_READ + AMBIGUOUS)
def test_turn_makes_no_fetch_for_third_party_or_unclear(text: str) -> None:
    fetcher = FakeFetcher()
    resp = _core(fetcher).handle(SaiRequest(input=text))
    assert fetcher.calls == [] and resp.metadata["read_sources"] == []


def test_http_chat_own_bracketed_reads_third_party_does_not(monkeypatch) -> None:
    fetcher = FakeFetcher()
    httpd, base = _serve(monkeypatch, _core(fetcher))
    try:
        s1, _ = _post(f"{base}/v1/chat", {"input": f"他說：幫我看「{V}」"})
        assert s1 == 200 and fetcher.calls == []
        s2, _ = _post(f"{base}/v1/chat", {"input": f"幫我看「{U}」"})
    finally:
        httpd.shutdown()
    assert s2 == 200 and fetcher.calls == [U]
