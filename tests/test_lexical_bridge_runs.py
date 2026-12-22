"""The tokenizer splits a word where the script changes, one run per stretch."""

from __future__ import annotations

from sai.runtime.lexical_bridge import _split_runs, is_spaceless, spaceless_runs, straddle_bigrams, words

SAMPLES = [
    "現金流",
    "AI工具",
    "工具AI",
    "a現b金c",
    "Prompt設計v2版",
    "カタカナとひらがな",
    "x",
    "流",
    "㐀䶿",
    "한국어설계",
    "9月3日",
    "ー・゠",
]


def _by_character(word: str) -> list[tuple[str, bool]]:
    runs: list[tuple[str, bool]] = []
    for ch in word:
        if runs and runs[-1][1] == is_spaceless(ch):
            runs[-1] = (runs[-1][0] + ch, runs[-1][1])
        else:
            runs.append((ch, is_spaceless(ch)))
    return runs


def test_a_word_splits_where_the_script_changes() -> None:
    for word in SAMPLES:
        assert _split_runs(word) == _by_character(word), word
    assert _split_runs("Prompt設計v2版") == [("Prompt", False), ("設計", True), ("v2", False), ("版", True)]
    assert _split_runs("") == []


def test_spaceless_runs_come_from_inside_words_only() -> None:
    assert spaceless_runs("用 AI工具 寫 Prompt，很快") == ["用", "工具", "寫", "很快"]
    assert words("用 AI工具，很快") == ["用", "AI工具", "很快"]
    # The middle dot is spaceless script but no word character, so it ends a run.
    assert spaceless_runs("カタ・カナ") == ["カタ", "カナ"]


def test_bigrams_straddle_a_question_particle_only_where_one_is() -> None:
    assert straddle_bigrams("現金流優先於利潤") == set()
    assert straddle_bigrams("Kubernetes rolling updates") == set()
    assert straddle_bigrams("") == set()
    # Folded to Simplified: 么算 crosses the end of 怎么, 流怎 its start.
    assert straddle_bigrams("現金流怎麼算") == {"流怎", "么算"}
    assert straddle_bigrams("怎麼") == set()
