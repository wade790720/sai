"""The first split of a collection's files: Knowledge, or the person's own Personal Context."""

from __future__ import annotations

import re

KNOWLEDGE, PERSONAL = "knowledge", "personal"

_PLAN = re.compile(r"路線圖|執行計畫|計畫|計劃|roadmap|(?<![a-z])plans?(?![a-z])", re.IGNORECASE)
_GOAL = re.compile(r"目標|願景|(?<![a-z])(goals?|okrs?)(?![a-z])", re.IGNORECASE)
_METHOD = re.compile(r"萃取|拆解|心得|筆記|我的|(?<![a-z])(my|method|notes|breakdown)(?![a-z])", re.IGNORECASE)
_STYLE = re.compile(r"風格|喜歡|參考|(?<![a-z])(style|mood|inspiration|reference|liked?)(?![a-z])", re.IGNORECASE)
_EN_FIRST = re.compile(r"\b(I|I'm|I've|my|me|mine)\b")
_EN_WORD = re.compile(r"[A-Za-z]+")


def _first_person(text: str) -> bool:
    zh = text.count("我") - text.count("我們")
    if zh >= 5 and 1000 * zh / max(len(text), 1) >= 8:
        return True
    words = len(_EN_WORD.findall(text))
    hits = len(_EN_FIRST.findall(text))
    return hits >= 5 and hits / max(words, 1) >= 0.05


def triage_document(path: str, text: str) -> tuple[str, str | None, list[str]]:
    name = path.lower()
    signals: list[str] = []
    category = None
    if _PLAN.search(name):
        signals.append("name_plan")
        category = "PROJECT"
    if _GOAL.search(name):
        signals.append("name_goal")
        category = category or "GOAL"
    if _METHOD.search(name):
        signals.append("name_method")
        category = category or "PREFERENCE"
    if _first_person(text):
        signals.append("first_person")
        category = category or "PREFERENCE"
    return (PERSONAL if category else KNOWLEDGE), category, signals


def triage_image(path: str, folder_has_documents: bool) -> tuple[bool, list[str]]:
    """An image no HTML page references: a style or reference image of the
    Owner's (Personal Context) only on a signal; otherwise it is not Knowledge."""
    signals = []
    if _STYLE.search(path):
        signals.append("name_style")
    if not folder_has_documents:
        signals.append("images_without_text")
    return bool(signals), signals
