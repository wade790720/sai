"""Garbled-text check for one source (INGEST-CLEAN-001). Deterministic, no model.

A low-quality source is flagged, never repaired or dropped: the Owner decides.
"""

from __future__ import annotations

import re
from typing import Any

QUALITY_VERSION = "quality.v1"

# UTF-8 bytes read as Big5/CP950 turn common words into these rare characters
# (measured: 我們 / 現金流 / 學習 ... decoded wrongly). Common characters that also
# showed up (亦, 抵, 梯 ...) are left out, so ordinary text never hits.
_BIG5_MOJIBAKE = frozenset("隞臭貊銝憭舐瘚蝞摰閬箸閮隢暸澆憿摮憒雿鞎誑撟怠瘙箇鈭箏扳冽嚗璈蝧靘頞撱瘜砌霈餈喃桅")
# UTF-8 bytes read as Latin-1 / CP1252: "é" becomes "Ã©", ", " becomes "â€"".
_LATIN1_MOJIBAKE = re.compile(r"Ã[\u0080-ÿ]|â€|Â[\u0080-¿ ]")
_CJK = re.compile(r"[㐀-䶿一-鿿]")
_LETTER = re.compile(r"[^\W\d_]")
_CONTROL = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]")
# OCR that put a space between every ideograph: "一 個 人 的".
_SPACED_CJK = re.compile(r"(?:[一-鿿] ){3,}[一-鿿]")
_WORD = re.compile(r"[A-Za-z]+")

#: Thresholds. Any one alone flags the source.
LIMITS = {
    "replacement_ratio": 0.005,  # U+FFFD per non-space character
    "control_ratio": 0.005,
    "big5_mojibake_ratio": 0.05,  # marker characters per CJK character (and at least 5 of them)
    "latin1_mojibake_ratio": 0.005,
    "text_ratio_min": 0.3,  # letters (any script) per non-space character; a numeric table still passes
    "spaced_cjk_ratio": 0.3,  # CJK characters inside "一 個 人" runs per CJK character
    "single_letter_word_ratio": 0.4,  # "b r o k e n" OCR: one-letter words per Latin word (20+ words)
}


def text_quality(text: str) -> dict[str, Any]:
    """{version, low_quality, flags, metrics}. Empty text is not judged here (intake refuses it)."""
    text = text or ""
    body = re.sub(r"\s", "", text)
    n = len(body) or 1
    cjk = len(_CJK.findall(text))
    words = _WORD.findall(text)
    big5 = sum(1 for ch in text if ch in _BIG5_MOJIBAKE)
    spaced = sum(len(_CJK.findall(m.group(0))) for m in _SPACED_CJK.finditer(text))
    metrics = {
        "replacement_ratio": text.count("�") / n,
        "control_ratio": len(_CONTROL.findall(text)) / n,
        "big5_mojibake_ratio": big5 / cjk if cjk else 0.0,
        "latin1_mojibake_ratio": len(_LATIN1_MOJIBAKE.findall(text)) / n,
        "text_ratio": len(_LETTER.findall(body)) / n,
        "spaced_cjk_ratio": spaced / cjk if cjk else 0.0,
        "single_letter_word_ratio": (sum(1 for w in words if len(w) == 1) / len(words)) if len(words) >= 20 else 0.0,
    }
    flags = [name for name in ("replacement_ratio", "control_ratio", "latin1_mojibake_ratio",
                               "spaced_cjk_ratio", "single_letter_word_ratio")
             if metrics[name] > LIMITS[name]]
    if big5 >= 5 and metrics["big5_mojibake_ratio"] > LIMITS["big5_mojibake_ratio"]:
        flags.append("big5_mojibake_ratio")
    if body and metrics["text_ratio"] < LIMITS["text_ratio_min"]:
        flags.append("text_ratio")
    return {
        "version": QUALITY_VERSION,
        "low_quality": bool(flags),
        "flags": flags,
        "metrics": {k: round(v, 4) for k, v in metrics.items()},
    }


def is_low_quality(quality: Any) -> bool:
    return isinstance(quality, dict) and bool(quality.get("low_quality"))
