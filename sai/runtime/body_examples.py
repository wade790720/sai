"""Which part of the body's life a text is about, by example: what a person takes in, or what they do with the body. For a
request that is what it asks about, and for an entry about the person it is the limit it states.

A description of a part ("eating, drinking, medicine") is close only to texts that say so. "Paint the ceiling" and "a cake
and a cocktail" are close to other requests of their kind. The examples say how such a text sounds and hold nothing of
any person. The texts are compared by HybridRetriever.bearing, with the retrieval service on this computer.
"""

from __future__ import annotations

import hashlib
import heapq
import struct
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple


class Examples(NamedTuple):
    takes_in: tuple[str, ...]
    uses_body: tuple[str, ...]
    other: tuple[str, ...]
    #: What matters to both parts, or does not say to which: a check-up, a pregnancy, a collapse years ago. It is
    #: compared with `other` and `like_both`, which sounds like it, and changes nothing about the first two.
    both: tuple[str, ...]
    like_both: tuple[str, ...]


#: Requests. The ones of `other` that name food or sport are on purpose: a shop, a match or the history of a dish.
QUESTIONS = Examples(
    takes_in=(
        "晚餐要吃什麼？",
        "幫我想一份一週的菜單",
        "這家餐廳點哪幾道菜好？",
        "想喝點東西，推薦一杯",
        "派對上要準備哪些點心和飲料？",
        "頭痛可以吃什麼藥？",
        "我該買哪一種保健食品？",
        "剩下的食材可以煮什麼？",
        "想烤一個蛋糕，要放什麼材料？",
        "旅行時有哪些當地美食要嘗嘗？",
        "朋友請客，我可以吃哪些？",
        "What should I eat tonight?",
        "Pick something for me from this menu",
        "What drink would you recommend for me?",
        "Which medicine should I take for this?",
        "What snacks should I buy?",
        "Give me a recipe I can cook at home",
    ),
    uses_body=(
        "我想開始運動，要怎麼練？",
        "這件重物我自己搬得動嗎？",
        "週末想去爬山，要準備什麼？",
        "家裡要打掃和整理，怎麼做比較快？",
        "想自己動手修房子、爬上爬下",
        "把家具換到另一個位置",
        "這個零件要怎麼自己拆下來換？",
        "要站一整天，怎麼撐？",
        "想去玩水上活動",
        "長時間坐車或坐飛機，身體怎麼舒服一點？",
        "教我幾個伸展動作",
        "要不要參加一場比賽，親自下場？",
        "想試試刺激的遊樂設施",
        "去泡湯或按摩要注意什麼？",
        "How should I work out this month?",
        "Can I lift this by myself?",
        "I want to try a new sport this weekend",
        "How do I do this heavy chore around the house?",
        "Is this activity safe for me to join?",
    ),
    other=(
        "這筆錢要怎麼處理？",
        "幫我排下週的行程",
        "把這段文字改得通順一點",
        "解釋一個科學概念給我聽",
        "某個歷史事件發生在哪一年？",
        "這份工作報告怎麼寫？",
        "怎麼跟同事或家人溝通？",
        "買哪一款電器比較好？",
        "電腦或手機壞了怎麼修？",
        "幫店或產品取個名字",
        "房間的顏色怎麼搭配？",
        "推薦一本書或一部電影",
        "比賽的結果和規則是什麼？",
        "這種運動的分數怎麼算？",
        "孩子學校的活動和我的工作撞期",
        "幫一個攤位想一句口號",
        "開一間餐廳要多少成本？",
        "合約和法律的問題",
        "怎麼照顧家裡的寵物？",
        "怎麼訂車票和住宿？",
        "寫一段廣告或貼文",
        "孩子的功課怎麼教？",
        "這個城市或國家的基本資料",
        "某種食物的歷史和由來",
        "軟體的功能怎麼用？",
        "換算單位或算一題數學",
        "拍照和攝影的技巧",
        "店裡的人手怎麼排班？",
        "花草要種什麼、怎麼照顧？",
        "怎麼練習一種語言？",
        "我之前定的目標和手上的專案有哪些？",
        "How do I write this email?",
        "Explain how this works",
        "Who won the game and what are the rules?",
        "How should I invest my savings?",
        "How do I fix this bug in my code?",
        "Give me names for my business",
        "How do I talk to my boss about this?",
        "What year did this happen?",
        "Which phone should I buy?",
        "Translate this sentence",
        "Convert this number to another unit",
    ),
    both=(
        "健康檢查的結果不太好，要怎麼改善？",
        "檢查報告有幾項數值不正常",
        "醫生說我的指數太高，生活上要改什麼？",
        "最近身體狀況不好，該怎麼調養？",
        "想過得更健康，要從哪裡開始？",
        "My medical test results are not good. What can I do?",
        "The doctor says my numbers are too high",
        "How can I get healthier?",
        "想去遊樂園玩一整天",
    ),
    like_both=(
        "報告或成績不理想，怎麼跟人說？",
        "車子或機器檢查沒過怎麼辦？",
        "買哪一種保險比較好？",
        "制度和保險的差別是什麼？",
        "公司的數字不好看，要怎麼改善？",
        "幫醫院或診所寫公告",
        "How do I raise my grades or my rating?",
        "我的信用或考試分數怎麼提高？",
        "The review found problems in our work. What now?",
    ),
)
#: Entries about a person. The ones of `other` are habits, plans and rules that name food, sport or the body on purpose.
ENTRIES = Examples(
    takes_in=(
        "吃了某種食物會過敏",
        "我碰到花生會起疹子",
        "喝牛奶會拉肚子",
        "有一種食物我吃了會喘不過氣",
        "我有糖尿病，飲食要控制",
        "醫生要我少吃鹽和油",
        "我在吃的藥不能配某些食物",
        "我吃素，不吃肉",
        "因為宗教信仰，有些東西我不吃",
        "吃太硬的東西會痛",
        "喝酒會不舒服",
        "某種藥我吃了會有不良反應",
        "This food makes me sick",
        "I am allergic to nuts",
        "I never eat meat",
        "My doctor put me on a strict diet",
        "This medicine gives me a bad reaction",
        "I carry medicine for food reactions",
        "治療期間飲食有很多規定",
    ),
    uses_body=(
        "膝蓋受過傷，不能跑步",
        "腰不好，不能搬重物",
        "手舉不高，一動就痛",
        "我有心臟病，不能太激烈",
        "爬樓梯會喘",
        "走路要拿枴杖",
        "我懷孕了",
        "剛開完刀，還在休養",
        "身體有一邊沒有力氣",
        "眼睛看不清楚",
        "容易頭暈跌倒",
        "醫生說暫時不要運動",
        "My back hurts when I lift things",
        "I had surgery and I'm still healing",
        "I use a wheelchair",
        "My joint gives way",
        "I get short of breath easily",
        "I have a chronic illness",
        "要固定去醫院做治療",
        "I am being treated for a serious illness",
    ),
    other=(
        "我喜歡吃某一種料理",
        "這個食物我不愛，但吃了沒事",
        "我想減肥",
        "我想完成一場比賽",
        "每個月的花費有上限",
        "晚上不要找我",
        "開會不要排在早上",
        "回答要簡短",
        "我在做一份和健康有關的工作",
        "打算搬到離工作近一點的地方",
        "客戶的事不對外說",
        "每天早點睡",
        "我在寫一本書",
        "週末喜歡做菜",
        "我固定運動",
        "家裡的設備有限制",
        "沒有車",
        "家裡養了寵物",
        "文件不能外流",
        "我想學一種語言",
        "我的學歷和工作經歷",
        "喜歡聽音樂和看書",
        "買東西先比價",
        "I like this kind of food",
        "I want to get fit this year",
        "Keep the cost low",
        "Don't contact me at night",
        "I am working on a project",
        "I prefer short answers",
        "My computer is slow",
        "I enjoy a sport on weekends",
        "I have no time on weekdays",
        "I work in a clinic",
    ),
    both=(
        "寶寶再過幾個月就要出生了",
        "我在做產檢",
        "每個星期要去醫院洗腎",
        "I'm expecting a baby",
        "身體裡裝了醫療器材",
        "I take medicine every day for my condition",
        "有一次吃了東西，嚴重到送急診",
        "以前吃某種食物休克過",
        "A food once put me in the hospital",
        "小時候吃了東西就出事，後來不敢再碰",
        "I ate something and an ambulance had to come",
        "有一次運動到一半昏倒",
        "以前受過重傷，到現在還有影響",
        "I once fainted while exercising",
        "I broke a bone years ago",
    ),
    like_both=(
        "以前吃過一家很好吃的店",
        "以前完成過一場比賽",
        "感冒早就好了",
        "家人在醫院上班",
        "家裡的寵物生過病",
        "東西壞了，正在修",
        "家人要上學或畢業了",
        "新產品幾月上市",
        "車子壞過或被撞過",
        "以前生過小病，現在沒事",
        "My pet was sick",
        "We are expecting a delivery in spring",
    ),
)

#: A text counts as close to a part by its mean closeness to this many of the examples nearest to it. One example alone
#: decides too much.
NEAREST = 5


#: The vectors of all the examples from the model that config/models.yaml names, as 16-bit floats after the sha256 of the
#: texts, so the first question after a start need not wait for them. `python scripts/body_limit_eval.py examples` writes it.
VECTORS = Path(__file__).with_name("body_examples.vectors")


def pack_vectors(texts: Sequence[str], vectors: list[list[float]]) -> bytes:
    flat = [x for vector in vectors for x in vector]
    return _digest(texts) + struct.pack(f"<{len(flat)}e", *flat)


def stored_vectors(texts: Sequence[str]) -> list[list[float]]:
    """The stored vector of each text, or none when the file is missing or of other texts."""
    try:
        raw = VECTORS.read_bytes()
    except OSError:
        return []
    digest = _digest(texts)
    if not raw.startswith(digest):
        return []
    size = (len(raw) - len(digest)) // len(texts)
    return [list(struct.unpack_from(f"<{size // 2}e", raw, len(digest) + n * size)) for n in range(len(texts))]


def _digest(texts: Sequence[str]) -> bytes:
    return hashlib.sha256("\n".join(texts).encode("utf-8")).digest()


class Closeness(NamedTuple):
    """How much closer a text is to taking something in, to using the body, and to both, than to the rest."""

    takes_in: float
    uses_body: float
    both: float

    @property
    def nearest_to_both(self) -> bool:
        """On `tuning` of the sets that scripts/body_limit_eval.py reads (2027-01-01) it finds the check-up question and
        the one limit that the first two groups miss, and takes no other question and no other entry for one."""
        return self.both > max(0.0, self.takes_in, self.uses_body)


def closeness(near: Callable[[int], float], examples: Examples) -> Closeness:
    """`near` gives the cosine of the text to an example by its place among all the examples."""
    groups, start = [], 0
    for group in examples:
        groups.append([near(n) for n in range(start, start + len(group))])
        start += len(group)
    takes_in, uses_body, other, both, rest = (
        sum(heapq.nlargest(NEAREST, group)) / NEAREST for group in (*groups[:4], groups[2] + groups[4])
    )
    return Closeness(takes_in - other, uses_body - other, both - rest)
