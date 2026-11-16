"""SAI-401: candidate recall precision guards for Chinese questions, and the known gap.

Candidate recall keeps main's lexical rule: a candidate needs two shared terms
(MIN_SCORE 2). A Chinese question often names its topic with one word (棄兵,
心態), one bigram, so it scores 1 and recalls nothing. Two rules that let one
shared word through were tried and failed review (PR #196): the same word means
different things (壓力 for a tyre, 帳戶 at a bank), and no lexical filter can tell
those apart. Short Chinese questions are left to semantic recall, a later ticket.

1. Precision guards: unrelated question/concept pairs from both reviews recall
   nothing, and a long everyday question admits only main's 8. They pass on
   main and must keep passing when semantic recall lands.
2. Known gap: related pairs that are not recalled today. Strict xfail, so the
   change that fixes one must update it.
3. One word is one term: the overlapping bigrams of a three- or
   four-character word or idiom no longer pass MIN_SCORE alone, in any
   alignment. A question that holds a concept's whole four-character name
   keeps two terms; two independent shared words still recall.
4. Never above main: the new count is never higher than main's chain count,
   also for names that repeat a bigram (哈哈哈哈).

Synthetic isolated stores only. No model calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.runtime.candidate_recall import retrieve_candidates

WS = "workspace.local-default"
RUN = "run_0123456789ab"
USER = {"origin": "USER_STATEMENT", "run_id": RUN}
SEMANTIC = "SAI-401: one shared Chinese word scores 1 < MIN_SCORE 2; semantic recall (later ticket) is the fix"


def _recall(tmp_path: Path, question: str, concepts) -> list[str]:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    ref = UniverseRef.for_workspace(WS)
    plane = CognitivePlane(ref, candidates=store, growth=GrowthEventStore(persist=False), run_id=RUN)
    for name, description, *kw in concepts:
        plane.propose_concept(canonical_name=name, description=description, provenance=dict(USER), **(kw[0] if kw else {}))
    return [r.title for r in retrieve_candidates(request_text=question, owner=ref, store=store, limit=999)]


# ------------------------------------------------------------ 1. precision guards

UNRELATED = {
    # first review of PR #196
    "a1 的確 straddles 的確定": ("我的確不知道該怎麼辦", [("的確定性原理", "物理學")]),
    "a2 問題": ("這個問題我想了很久", [("問題解決框架", "管理顧問方法")]),
    "a3 可以": ("我可以休息嗎", [("可以信任的人", "人際")]),
    "a4 知道": ("我想知道今天天氣", [("知道分子", "社會學名詞")]),
    "b1 時間": ("我沒時間下棋", [("時間序列分析", "統計方法")]),
    "b2 學習": ("學習彈鋼琴要多久？", [("機器學習", "統計模型")]),
    "b3 方法": ("有什麼方法可以減肥？", [("科學方法", "假設與驗證")]),
    "c1 人生 inside 工人生產": ("工人生產力怎麼提升？", [("人生", "生命意義")]),
    "c2 國王 inside 中國王朝": ("中國王朝的更替", [("國王的新衣", "童話")]),
    "c3 心態 inside 中心態度": ("他的中心態度很消極", [("成長型心態", "能力可發展")]),
    "c4 兵開 straddle": ("棄兵開局好嗎", [("兵開", "x")]),
    "d1 ROI + 分析": ("ROI分析怎麼做？", [("ROI計算", "投資報酬"), ("分析框架", "x")]),
    "d2 效能": ("Python的效能", [("效能調校", "x")]),
    # second review of PR #196
    "g1 時間": ("今天好累，沒時間。", [("時間", "物理量")]),
    "g2 時間管理": ("我真的沒時間？", [("時間管理", "安排時間的方法")]),
    "g3 人生": ("人生好難。", [("人生", "生命意義")]),
    "g4 人生意義": ("我覺得好累，人生", [("人生意義", "x")]),
    "g5 問題意識": ("問題是我不會煮飯", [("問題意識", "社會學")]),
    "g6 沒問題": ("老闆說沒問題", [("問題解決框架", "顧問")]),
    "g7 成長": ("小孩怎麼成長？", [("成長型心態", "能力可發展")]),
    "g8 模型": ("我想買模型", [("模型", "機器學習模型")]),
    "g9 拼模型": ("週末去拼模型", [("語言模型", "LLM")]),
    "g10 分析": ("幫我分析", [("時間序列分析", "統計")]),
    "g11 學習": ("學習好累", [("學習遷移", "x")]),
    "g12 方法": ("有沒有方法？", [("科學方法", "x")]),
    "g13 習慣": ("我有熬夜的習慣", [("習慣養成", "x")]),
    "g14 壓力 of a tyre": ("輪胎要打多少壓力？", [("壓力測試", "軟體測試")]),
    "g15 記憶 of a phone": ("我的手機沒記憶", [("長期記憶", "心理學")]),
    "g16 帳戶 at a bank": ("怎麼開銀行帳戶？", [("心理帳戶", "行為經濟學")]),
    "g17 效應": ("天氣好熱", [("溫室效應", "x")]),
    "g18 選擇": ("選擇晚餐吃什麼", [("選擇悖論", "x")]),
    "g19 情緒": ("他今天有情緒", [("情緒勞動", "服務業")]),
    "g20 成本": ("這頓飯什麼成本", [("成本沉沒", "x")]),
    "g21 框架 of glasses": ("眼鏡換框架", [("框架效應", "x")]),
    "g22 朋友": ("朋友來了", [("朋友圈效應", "x")]),
    "p1 時間 + Latin": ("沒時間啊", [("時間-v2", "x")]),
    "p2 學習 in brackets": ("學習", [("「機器學習」", "x")]),
    "p4 心態 + Latin": ("心態", [("心態-growth", "x")]),
    "m1 公式": ("Excel公式怎麼寫？", [("公式化思考", "x")]),
    "m2 電池": ("iPhone電池", [("電池理論", "x")]),
    "s1 时间 Simplified": ("没时间。", [("時間序列分析", "統計")]),
    "s2 压力 Simplified": ("轮胎要打多少压力？", [("壓力測試", "軟體測試")]),
    # the executor's own negatives
    "n1 什麼 / 我們 function words": ("什麼時候我們該休息？", [("什麼是現金流", "現金流入與流出"), ("我們的預算", "每月開支")]),
    "n2 決策 in a description only": ("下棋能教我哪些人生中做決策的道理？", [("時間壓力誘導的認知窄化", "在時間壓力下，決策者縮小搜索深度")]),
    "n3 錯 / 棋 one character": ("我下棋時一犯錯就接連崩盤，該怎麼辦？", [("錯誤連鎖效應", "初始錯誤觸發補救行為"), ("棋", "")]),
}


@pytest.mark.parametrize("case", sorted(UNRELATED))
def test_unrelated_concept_is_not_recalled(tmp_path: Path, case: str) -> None:
    question, concepts = UNRELATED[case]
    assert _recall(tmp_path, question, concepts) == []


FLOOD_TITLES = (
    "時間管理 學習曲線 人生意義 問題解決 方法論 工作效率 生活習慣 比賽策略 朋友關係 身體健康 心理壓力 思考框架 "
    "知識管理 選擇困難 目標設定 情緒調節 溝通技巧 決定疲勞 經驗法則 能力圈 成本效益 長期主義 時間偏好 學習遷移 "
    "人生階段 問題意識 生活品質 工作倫理 朋友圈效應 身體記憶 心理帳戶 思考速度 知識詛咒 選擇悖論 目標漂移 情緒勞動 "
    "溝通成本 決定論 經驗主義 能力陷阱 成本沉沒 長期記憶 比賽心理 方法偏誤 健康焦慮 壓力測試 框架效應 習慣養成 "
    "效率工資 策略思維"
).split()
FLOOD_QUESTION = (
    "最近工作和生活都很有壓力，時間不夠，學習也沒效率，朋友說要調整心理和身體健康，"
    "我想知道有什麼方法、經驗、策略或思考框架可以幫我做選擇、設定目標、管理情緒、改善溝通，還有比賽前怎麼準備？"
)


def test_a_long_everyday_question_admits_only_two_term_matches(tmp_path: Path) -> None:
    got = _recall(tmp_path, FLOOD_QUESTION, [(t, "無關的說明文字") for t in FLOOD_TITLES])
    assert len(got) == 8  # main's count: each of the 8 shares two or more terms with the question


# ------------------------------------------------------------ 2. known gap (strict xfail)

RELATED_NOT_RECALLED = {
    # the five SAI-392 questions against the stored concept a reader would pick
    "SAI-392 Q1": ("我下棋時一犯錯就接連崩盤，該怎麼辦？",
                   ("錯誤連鎖效應", "初始錯誤觸發情緒驅動的補救行為（如急於挽回損失），導致次級錯誤，加劇系統性偏離目標狀態。")),
    "SAI-392 Q2": ("為什麼很多業餘棋手不願意棄兵？", ("棄兵開局", "主動送出一兵以換取更快的出子與攻勢")),
    "SAI-392 Q3": ("下棋能教我哪些人生中做決策的道理？",
                   ("實踐智慧", "在具體情境中辨識並實現適切行動的能力，無法由抽象規則推導，須經經驗養成。")),
    "SAI-392 Q4": ("比賽前很緊張，怎麼調整心態？",
                   ("生理反應重評估", "將壓力引發的生理喚醒（如心跳加快）主觀解讀為興奮而非焦慮，從而改善表現的調節策略。")),
    "SAI-392 Q5": ("背開局有用嗎？要怎麼練才會真的變強？",
                   ("組塊化記憶", "專家將資訊組織為高階、有意義的單元（組塊）進行記憶，而非孤立元素；此能力是領域專長的核心標誌，依賴經驗與刻意練習形成。")),
    # one word names the concept
    "心態 Traditional": ("比賽前很緊張，怎麼調整心態？", ("成長型心態", "認為能力可透過努力與策略發展")),
    "心态 Simplified question": ("怎么调整心态？", ("成長型心態", "能力")),
    "心態 Simplified concept": ("怎麼調整心態？", ("成长型心态", "能力")),
    "开局 Simplified question": ("背开局有用吗", ("開局目標", "x")),
    "開局 Simplified concept": ("背開局有用嗎", ("开局目标", "x")),
    "人生 alias": ("怎麼看人生？", ("Life philosophy", "x", {"aliases": ["人生"]})),
}


@pytest.mark.xfail(strict=True, reason=SEMANTIC)
@pytest.mark.parametrize("case", sorted(RELATED_NOT_RECALLED))
def test_related_chinese_concept_is_recalled(tmp_path: Path, case: str) -> None:
    question, concept = RELATED_NOT_RECALLED[case]
    assert _recall(tmp_path, question, [concept]) == [concept[0]]


# ------------------------------------------------------------ 3. one word is one term

UNRELATED_BUT_RECALLED_ON_MAIN = {
    # one three-character word gives two overlapping bigrams, so it counts as two terms
    "t1 不知道": ("我不知道", ("不知道的知識", "x")),
    "t2 為什麼": ("為什麼？", ("為什麼要問五次", "5 whys")),
    "t3 怎麼辦": ("怎麼辦", ("怎麼辦清單", "x")),
    "t4 是不是": ("是不是下雨", ("是不是謬誤", "x")),
    "j1 の意味": ("この意味は何ですか", ("人生の意味", "x")),
    # the same word said twice, or its first two characters said earlier
    "r1 怎麼了 then 怎麼辦": ("怎麼了？我該怎麼辦", ("怎麼辦清單", "x")),
    "r2 怎麼會 then 怎麼辦": ("怎麼會這樣，怎麼辦", ("怎麼辦清單", "x")),
    "r3 不知道 twice": ("我不知道，真的不知道", ("不知道的知識", "x")),
    "r4 什麼 then 為什麼": ("什麼？為什麼", ("為什麼要問五次", "x")),
    "r5 為什麼為什麼": ("為什麼為什麼", ("為什麼要問五次", "x")),
    # the question splits the word differently than the concept does
    "r6 知道 then 不知道": ("知道嗎？我不知道", ("不知道的知識", "x")),
    # a four-character word or idiom inside a longer concept name is one term
    "w1 亂七八糟": ("房間亂七八糟", ("亂七八糟定律", "x")),
    "w2 不好意思": ("不好意思，打擾了", ("不好意思的心理", "x")),
    # the concept text also splits the word in another alignment
    "a1 不知道 in the description": ("知道嗎？我不知道", ("不知道的知識", "知道自己不知道")),
    "a2 這麼辦 / 怎麼樣": ("就這麼辦吧，怎麼樣", ("怎麼辦清單", "那就這麼辦，怎麼樣都行")),
    "a3 什麼 / 為什麼": ("什麼？為什麼", ("為什麼要問五次", "問什麼都可以，為什麼")),
}


@pytest.mark.parametrize("case", sorted(UNRELATED_BUT_RECALLED_ON_MAIN))
def test_one_three_character_word_is_not_two_terms(tmp_path: Path, case: str) -> None:
    question, concept = UNRELATED_BUT_RECALLED_ON_MAIN[case]
    assert _recall(tmp_path, question, [concept]) == []


TWO_INDEPENDENT_TERMS = {
    # overlapping bigrams of one word count once; two separate words still recall
    "two words apart": ("我的預算和現金不夠", ("現金預算", "x")),
    "one four-character word is two terms": ("時間管理怎麼做", ("時間管理", "安排")),
    "three-character word plus another word": ("怎麼辦才能存錢", ("怎麼辦清單", "存錢的步驟")),
    "mixed Latin and Chinese": ("ROI預算", ("ROI預算表", "x")),
}


@pytest.mark.parametrize("case", sorted(TWO_INDEPENDENT_TERMS))
def test_two_independent_shared_terms_still_recall(tmp_path: Path, case: str) -> None:
    question, concept = TWO_INDEPENDENT_TERMS[case]
    assert _recall(tmp_path, question, [concept]) == [concept[0]]


# ------------------------------------------------------------ 4. never above main's rule

def _main_rule(question: str, shared: set[str]) -> int:
    """Main's chain count before SAI-455, kept here to prove the new rule only tightens."""
    from sai.runtime.lexical_bridge import _SPACELESS_SCRIPT, _WORD_RE, _split_runs
    from sai.text_fold import fold_script

    bigrams = {t for t in shared if len(t) == 2 and all(_SPACELESS_SCRIPT.match(c) for c in t)}
    counted: set[str] = set()
    for word in _WORD_RE.findall(fold_script(question)):
        for run, spaceless in _split_runs(word):
            i = 0
            while spaceless and i < len(run) - 1:
                if run[i : i + 2] in bigrams:
                    counted.add(run[i : i + 2])
                    i += 2
                else:
                    i += 1
    return len(shared - bigrams) + len(counted)


def _scores(question: str, title: str, description: str) -> tuple[int, int]:
    from sai.runtime.candidate_recall import _shared_terms
    from sai.runtime.lexical_bridge import scoring_tokens

    body = f"{title} {description}"
    shared = scoring_tokens(question) & scoring_tokens(body)
    new = _shared_terms(question, body, [title], shared)
    old = min(_main_rule(question, shared), _main_rule(body, shared))
    assert new <= len(shared)
    return new, old


@pytest.mark.parametrize("name", ["哈哈哈哈", "哈哈哈哈哈好", "呵呵呵呵呵呵"])
def test_a_repeated_bigram_name_scores_no_higher_than_main(name: str) -> None:
    new, old = _scores(name, name, "x")
    assert new <= old


def test_random_names_with_repeated_bigrams_never_score_above_main() -> None:
    import random

    rng = random.Random(455)
    alphabet = "哈呵時間管理知道不好"
    for _ in range(3000):
        name = "".join(rng.choice(alphabet[: rng.randint(2, 10)]) for _ in range(rng.randint(2, 8)))
        pad = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 3))) for _ in range(2)]
        question = pad[0] + name + pad[1]
        description = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
        new, old = _scores(question, name, description)
        assert new <= old, (question, name, description)


# ------------------------------------------------------------ 5. a name the tokenizer splits

@pytest.mark.parametrize("name", ["ド・モルガンの法則", "ル・コルビュジエ"])
def test_a_name_with_a_non_word_character_does_not_break_recall(tmp_path: Path, name: str) -> None:
    assert _recall(tmp_path, f"{name}とは", [(name, "x")]) == [name]


def test_any_spaceless_character_at_any_position_never_raises() -> None:
    from sai.runtime.candidate_recall import _shared_terms
    from sai.runtime.lexical_bridge import _SPACELESS_SCRIPT, scoring_tokens

    # Every character _SPACELESS_SCRIPT accepts (all inside U+3000..U+9FFF), at
    # each position of a short name, through the shared-token step that
    # retrieve_candidates runs.
    chars = [chr(c) for c in range(0x3000, 0xA000) if _SPACELESS_SCRIPT.match(chr(c))]
    assert "・" in chars and "゠" in chars
    for ch in chars:
        for i in range(4):
            name = "時間管理"[:i] + ch + "時間管理"[i + 1 :]
            question, body = f"{name}とは", f"{name} x"
            _shared_terms(question, body, [name], scoring_tokens(question) & scoring_tokens(body))
