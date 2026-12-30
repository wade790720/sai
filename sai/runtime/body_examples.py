"""Which part of the body's life a text is about, by example: what a person takes in, or what they do with the body.

A description of a part ("eating, drinking, medicine") is close only to texts that say so. "Paint the ceiling" and "a cake
and a cocktail" are close to other requests of their kind. The examples say how a request sounds and hold nothing of
any person. The texts are compared by HybridRetriever.bearing, with the retrieval service on this computer.
"""

from __future__ import annotations

import heapq
from collections.abc import Callable
from typing import NamedTuple


class Examples(NamedTuple):
    takes_in: tuple[str, ...]
    uses_body: tuple[str, ...]
    other: tuple[str, ...]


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
)
#: A text counts as close to a part by its mean closeness to this many of the examples nearest to it. One example alone
#: decides too much.
NEAREST = 5


def closeness(near: Callable[[int], float], examples: Examples) -> tuple[float, float]:
    """How much closer a text is to taking something in, and to using the body, than to the rest. `near` gives its
    cosine to an example by its place in takes_in + uses_body + other."""
    means, start = [], 0
    for group in examples:
        means.append(sum(heapq.nlargest(NEAREST, map(near, range(start, start + len(group))))) / NEAREST)
        start += len(group)
    takes_in, uses_body, other = means
    return takes_in - other, uses_body - other
