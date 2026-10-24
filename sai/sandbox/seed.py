"""Deterministic sandbox demo data (SPEC `sandbox.seed`), written through the
normal SaiCore methods and stores. Every text says it is demo content.

Same `today` -> same content and counts (ids and timestamps are new each run).
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.schema import SaiRequest
from sai.sandbox import SEED_MARKER, _remove_tree, assert_sandbox_root

REPO = Path(__file__).resolve().parents[2]
DEMO = "【示範】"
DEMO_EN = "[Demo] "
SEED_VERSION = 1

# The guided tour asks these; the demo provider answers them (sai/sandbox/provider.py).
# `reply_en` answers a question typed without CJK characters.
TOUR_QUESTIONS: list[dict[str, Any]] = [
    {"id": "pricing", "question": "What did I note about pricing?", "question_zh": "我對定價記了什麼？",
     "match": ["pricing", "price", "定價", "價格"],
     "reply": DEMO + "你記過定價的重點：「price on value, not on cost」——依價值定價，不要依成本定價，"
                     "先看客戶得到的價值。這是沙盒的示範回覆，沒有呼叫任何模型。",
     "reply_en": DEMO_EN + "You noted this about pricing: \"price on value, not on cost\" - start from the value "
                           "the customer gets. This is a sandbox demo reply; no model was called."},
    {"id": "recall", "question": "我標記過哪些複利的重點？", "match": ["複利"],
     "reply": DEMO + "你之前標記過兩個和複利有關的重點：一段影片說複利像滾雪球，你在筆記寫「時間比本金重要」。"
                     "這是沙盒的示範回覆，沒有呼叫任何模型。"},
    {"id": "skill", "question": "幫我做每週回顧", "match": ["每週回顧", "weekly review"],
     "reply": DEMO + "我用你安裝的示範技能 weekly-review 來做：一、這週完成了什麼？二、什麼卡住了？"
                     "三、下週最重要的一件事是什麼？這是沙盒的示範回覆，沒有呼叫任何模型。"},
    {"id": "pattern", "question": "我早上適合做深度工作嗎？", "match": ["早上適合"],
     "reply": DEMO + "根據你最近五天的每日回顧，你反覆寫下「早上適合深度工作」，這已經是你確認過的模式。"
                     "這是沙盒的示範回覆，沒有呼叫任何模型。"},
    {"id": "video", "question": "這支示範影片在講什麼？", "match": ["影片"],
     "reply": DEMO + "這支影片的示範逐字稿在講複利：越早開始、時間越長，效果越大。"
                     "逐字稿是示範文字，不是影片的原始字幕。這是沙盒的示範回覆，沒有呼叫任何模型。"},
]

# Seed-only conversations, so chat highlights have real messages to anchor on.
_CONV_DEEP_WORK = {"question": DEMO + "我想養成早上做深度工作的習慣，該怎麼開始？", "match": ["深度工作的習慣"],
                   "reply": DEMO + "先從每天早上第一個小時開始，把最重要的一件事做完。"
                                   "把手機放在另一個房間，連續做兩週再回顧效果。"}
_CONV_WRITING = {"question": DEMO + "寫作的時候要先寫大綱嗎？", "match": ["先寫大綱"],
                 "reply": DEMO + "很多人建議先寫大綱再動筆，但也有人先自由書寫，再整理結構。你可以兩種都試一次。"}

_CONV_PRICING = {"question": DEMO + "How should I think about pricing? 產品定價要怎麼想？",
                 "match": ["think about pricing"],
                 "reply": DEMO + "A simple rule: price on value, not on cost. 簡單的原則：依價值定價，不要依成本定價。"}

SCRIPT: list[dict[str, Any]] = [_CONV_DEEP_WORK, _CONV_WRITING, _CONV_PRICING, *TOUR_QUESTIONS]  # first match wins
DEFAULT_REPLY = DEMO + "這是沙盒的示範回覆：沙盒不呼叫任何模型，只回答導覽裡的問題。你可以試試導覽建議的問題。"
DEFAULT_REPLY_EN = (DEMO_EN + "This is a sandbox demo reply: the sandbox calls no model and only answers the "
                    "tour's questions. Try one of the questions the tour suggests.")

VIDEO_ID = "jNQXAC9IVRw"  # a public YouTube video; the transcript below is demo text, not its captions
TRANSCRIPT_LINES = [
    {"t": 0.0, "text": DEMO + "這是示範逐字稿，不是這支影片的原始字幕。"},
    {"t": 4.0, "text": "示範：今天聊聊複利。"},
    {"t": 8.0, "text": "複利就像滾雪球，時間越長越大。"},
    {"t": 13.0, "text": "示範：越早開始，效果越明顯。"},
]

DOMAINS = {
    "個人理財（示範）": ["複利（示範）", "緊急預備金（示範）", "定價（示範）"],
    "工作習慣（示範）": ["深度工作（示範）", "每週回顧（示範）"],
    "寫作（示範）": ["大綱（示範）", "自由書寫（示範）"],
}

PROJECTS = [
    ("【示範】寫完個人網站", DEMO + "這週把個人網站的首頁寫完。"),
    ("【示範】讀完一本理財書", DEMO + "每天讀二十頁，月底讀完。"),
]

SKILL_MD = """---
name: weekly-review
description: 【示範】每週回顧 weekly review：用三個問題回顧這一週，規劃下週。
---

# 每週回顧（示範技能）

這是沙盒的示範技能，不是你自己的技能。

1. 這週完成了什麼？
2. 什麼卡住了？為什麼？
3. 下週最重要的一件事是什麼？
"""

LEARNED = DEMO + "早上適合深度工作。"
ENERGY = [4, 3, 5, 2, 4]


def prepare_root(root: Path) -> None:
    """The sandbox root gets the repository's config (models, permissions, sai).
    A root with content but no seed marker is half seeded or half deleted, and a marker of
    another SEED_VERSION is stale demo data: either is wiped first, so the child reseeds."""
    stale = (read_marker(root) or {}).get("version") != SEED_VERSION
    if Path(root).is_dir() and stale and any(Path(root).iterdir()):
        _remove_tree(assert_sandbox_root(root))
    Path(root).mkdir(parents=True, exist_ok=True)
    if not (Path(root) / "config").exists() and (REPO / "config").is_dir():
        shutil.copytree(REPO / "config", Path(root) / "config")


def match_script(text: str) -> Optional[dict[str, Any]]:
    low = (text or "").lower()
    return next((s for s in SCRIPT if any(m.lower() in low for m in s["match"])), None)


def scripted_reply(text: str) -> tuple[Optional[dict[str, Any]], str]:
    """(matched script entry or None, reply in the question's language)."""
    hit = match_script(text)
    english = not re.search(r"[　-鿿＀-￯]", text or "")
    if hit is None:
        return None, DEFAULT_REPLY_EN if english else DEFAULT_REPLY
    return hit, hit["reply_en"] if english and "reply_en" in hit else hit["reply"]


def _chat(core: Any, question: str) -> tuple[str, str, Any]:
    """(thread_id, run_id, assistant message)."""
    resp, thread = core.chat(SaiRequest(input=question))
    msgs = core.conversations.list_messages(thread["id"], workspace_id=core.workspace_id)
    assistant = [m for m in msgs if str(m.role).upper() == "ASSISTANT"][-1]
    return thread["id"], resp.run_id, assistant


def _chat_anchor(thread_id: str, message: Any, quote: str) -> dict[str, Any]:
    start = message.content.index(quote)
    return {"kind": "chat", "thread_id": thread_id, "message_id": message.id, "start": start,
            "end": start + len(quote)}


def seed(core: Any, today: Optional[date] = None) -> dict[str, Any]:
    """Writes the demo Workspace into `core`'s stores. Returns a content summary."""
    today = today or date.today()
    ws = core.workspace_id

    # Concept candidates in three domains, placed in the world.
    concepts: dict[str, str] = {}
    for label, titles in DOMAINS.items():
        domain = core.domain_candidates.form_or_reinforce(
            workspace_id=ws, label=label,
            observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED,
                                          observation_ref=f"sandbox-seed:{label}", reason=DEMO + "沙盒示範領域",
                                          explicit_user_named=True))
        core.domain_candidates.confirm(domain.id, by="sandbox-seed")
        for title in titles:
            cand = core.growth.candidates.append(KnowledgeCandidate(
                kind=CandidateKind.CONCEPT, owner=core.growth.ref, title=title,
                payload={"canonical_name": title, "description": DEMO + f"沙盒示範概念：{title}"},
                provenance={"origin": "SANDBOX_DEMO_SEED"}, metadata={"demo": True, "domain": label}))
            concepts[title] = cand.id
            core.domain_placements.attach(workspace_id=ws, knowledge_ref=cand.id, domain_ref=domain.id,
                                          by="sandbox-seed", reason=DEMO + "沙盒示範放置")

    projects = [core.personal_context.create(category="PROJECT", title=t, content=c, origin="DECLARED",
                                             workspace_id=ws, metadata={"demo": True}) for t, c in PROJECTS]

    core.capture.save_transcript(ws, {"video_id": VIDEO_ID, "title": DEMO + "Me at the zoo（示範逐字稿）",
                                      "channel": DEMO + "示範頻道", "lines": TRANSCRIPT_LINES})

    t1, run1, m1 = _chat(core, _CONV_DEEP_WORK["question"])
    t2, run2, m2 = _chat(core, _CONV_WRITING["question"])
    t3, _, m3 = _chat(core, _CONV_PRICING["question"])

    video_quote = TRANSCRIPT_LINES[2]["text"]
    h_video = core.create_excerpt({
        "quote": video_quote, "note": DEMO + "複利的重點：時間比本金重要", "intent": "INSIGHT",
        "anchor": {"kind": "video", "source_ref": f"youtube:{VIDEO_ID}", "t_start": 8.0, "t_end": 12.0},
        "filing_ref": concepts["複利（示範）"]})
    q_apply = "把最重要的一件事做完"
    h_apply = core.create_excerpt({"quote": q_apply, "note": DEMO + "每天早上先做最重要的一件事", "intent": "APPLY",
                                   "anchor": _chat_anchor(t1, m1, q_apply), "filing_ref": concepts["深度工作（示範）"]})
    q_question = "把手機放在另一個房間"
    h_question = core.create_excerpt({"quote": q_question, "note": DEMO + "這個做法對我的工作適用嗎？",
                                      "intent": "QUESTION", "anchor": _chat_anchor(t1, m1, q_question)})  # unfiled
    q_disagree = "先寫大綱再動筆"
    h_disagree = core.create_excerpt({"quote": q_disagree, "note": DEMO + "我比較喜歡先自由書寫",
                                      "intent": "DISAGREE", "anchor": _chat_anchor(t2, m2, q_disagree),
                                      "filing_ref": concepts["大綱（示範）"], "link_ids": [h_apply.id]})

    q_pricing = "price on value, not on cost"
    h_pricing = core.create_excerpt({
        "quote": q_pricing, "intent": "INSIGHT", "anchor": _chat_anchor(t3, m3, q_pricing),
        "note": DEMO + "My pricing note (notes) 定價筆記：I noted that customers pay for value. 我記了要先看客戶得到的價值。",
        "filing_ref": concepts["定價（示範）"]})

    # Five recent days of Daily Sync: plan, one item done, review, and a Case from each review.
    pattern_id = None
    for n, energy in enumerate(ENERGY, start=1):
        day = (today - timedelta(days=n)).isoformat()
        items = core.daily_draft(day)["plan"]["items"]
        plan = core.save_daily_plan(day, {"items": items, "status": "CONFIRMED", "expected_revision": 0})["plan"]
        core.set_daily_item_done(day, plan["items"][0]["id"], {"done": True, "expected_revision": plan["revision"]})
        core.save_daily_review(day, {"done": [plan["items"][0]["text"]], "deferred": [], "energy": energy,
                                     "blocked": DEMO + "下午會議太多", "learned": LEARNED,
                                     "expected_revision": 0})
        pattern_id = core.daily_review_case(day)["pattern_id"] or pattern_id
    pattern = core.confirm_memory(pattern_id, "CONFIRMED")

    skill = core.skills.save(ws, {"SKILL.md": SKILL_MD.encode("utf-8")}, {"kind": "INSTALLED"})
    core.skills.set_status(skill.id, ws, "ENABLED", install=True)

    core.record_outcome(run1, outcome_type="ACCEPTED", feedback=DEMO + "這個建議有用", user_confirmed=True)
    core.record_outcome(run2, outcome_type="PARTIAL", feedback=DEMO + "有一半適合我", user_confirmed=True)

    return {
        "domains": sorted(DOMAINS), "concepts": sorted(concepts), "projects": [p.title for p in projects],
        "video_id": VIDEO_ID, "threads": 3,
        "highlights": sorted((h.intent, h.quote) for h in (h_video, h_apply, h_question, h_disagree, h_pricing)),
        "daily_dates": [(today - timedelta(days=n)).isoformat() for n in range(1, len(ENERGY) + 1)],
        "pattern": {"title": pattern["title"], "status": pattern["status"]},
        "skill": skill.name, "tour": [t["question"] for t in TOUR_QUESTIONS],
    }


def read_marker(root: Path) -> Optional[dict[str, Any]]:
    try:
        return json.loads((Path(root) / SEED_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ensure_seeded(core: Any, root: Path) -> dict[str, Any]:
    """Seeds once per sandbox root. The marker is written LAST, only after a full seed,
    so a crash mid-seed leaves no marker and prepare_root wipes the root next start."""
    marker = read_marker(root)
    if marker is not None:
        return marker
    summary = seed(core)
    marker = {"seeded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "version": SEED_VERSION,
              "summary": summary}
    (Path(root) / SEED_MARKER).write_text(json.dumps(marker, ensure_ascii=False, indent=1), encoding="utf-8")
    return marker
