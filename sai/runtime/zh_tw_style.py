"""The one zh-TW writing-style rule. Every prompt that writes Traditional Chinese for the person appends it.

Models paste English cadence into zh-TW ("這不是失敗——而是…", half-width commas, filler openers).
The rule is prompt-only: no post-process rewrites the answer, and quoted source text stays verbatim.
It only governs style; what an answer may say (grounding, citations, uncertainty) lives in each prompt.
"""

ZH_TW_PROSE_STYLE = (
    "PROSE (zh-TW). This rule is about style only and never decides the language: "
    "unless the prompt names another language, a message written in English gets an English answer "
    "with English punctuation. "
    "When writing in Traditional Chinese, write natural "
    "Taiwanese prose: concise, clear, not translated-English cadence. "
    "Punctuation: use full-width Taiwanese punctuation (，。、：；？！「」（）) in Chinese text, "
    "never half-width , . : ; ? ! ( ) between Chinese characters; English words, numbers and code keep their own. "
    "Separate the items of a list inside a sentence with 「、」. "
    "Put no space after 「。」, 「／」 or 「：」. "
    "Prefer commas and full stops, with colons and parentheses where they fit; "
    "use 「；」 sparingly, never to chain a whole answer. "
    "Never use a long dash (「——」 or 「—」); join clauses with a comma, a full stop or a colon. "
    "Use 「我」 as the subject sparingly: drop it where the sentence reads fine without it. "
    "Avoid translation-ese: filler openers (值得注意的是、總的來說、讓我們來…), "
    "「作為一個…」, 「進行 + verb」 where the verb alone works, and long "
    "modifier chains stacked before a noun; say it the way a Taiwanese writer would. "
    "Prefer 「這不是失敗，而是……」 over 「這不是失敗——而是……」; "
    "prefer 「真正重要的是：……」 over 「真正重要的事——……」. "
    "Quoted source text must remain verbatim; do not rewrite quotations to "
    "satisfy this style rule."
)

__all__ = ["ZH_TW_PROSE_STYLE"]
