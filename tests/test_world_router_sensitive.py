"""looks_sensitive flags a sensitive personal attribute by whole English words, not by letters inside other words."""

from __future__ import annotations

import pytest

from sai.runtime.world_router import looks_sensitive


@pytest.mark.parametrize(
    "text",
    [
        "Archive project notes",
        "想整理 archive",
        "Go race detector",
        "stack trace of the crash",
        "embrace minimalism",
        "churchill biography",
        "a race condition in the cache",
    ],
)
def test_a_keyword_inside_another_word_is_not_sensitive(text: str) -> None:
    assert looks_sensitive(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "I am HIV positive",
        "my race and ethnicity",
        "diagnosed with cancer last year",
        "two chronic diseases",
        "racial background",
        "goes to church on Sundays",
        "我的宗教信仰",
        "有憂鬱症病史",
        "HIV陽性",
    ],
)
def test_a_sensitive_attribute_is_still_flagged(text: str) -> None:
    assert looks_sensitive(text) is True
