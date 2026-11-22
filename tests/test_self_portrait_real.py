"""ADR-120: one real-model run of 「Sai 認識的你」 (Qwen first). Runs only with SAI_TEST_REAL_PROVIDERS=1."""

from __future__ import annotations

import functools
import json
import os

import pytest

from sai.runtime.core import SaiCore
from tests.test_self_portrait import WS, item, say, stores  # pytest finds the stores fixture by its name in this module


@pytest.mark.real_provider
def test_qwen_writes_a_cited_article(stores, capsys):
    if not os.environ.get("DASHSCOPE_API_KEY"):
        pytest.skip("DASHSCOPE_API_KEY is not set")
    item(stores, "決策節奏", "做重要決定前，我需要一兩天沉澱，不喜歡被催")
    item(stores, "工作", "我在一家新創公司帶五個人的產品團隊")
    item(stores, "目標", "今年想把半馬跑進兩小時")
    item(stores, "可能偏內向", "在大型聚會後需要獨處恢復精力", guess=True)
    item(stores, "可能重視自主", "不喜歡被細節管理", guess=True)
    thread, _ = say(stores, "這週團隊在吵要不要延後上線，我想先睡一晚再決定。")
    say(stores, "週末去陽明山跑了 15 公里，配速比上個月快一點。", thread=thread)
    say(stores, "我最近在讀《原子習慣》，想把早起的習慣固定下來。")
    stores["about_you"].save(WS, "# 信念\n\n慢一點沒關係，方向對比較重要。\n\n# 最喜歡的電影\n\n花樣年華、千與千尋", None)

    core = SaiCore(prefer_mock=False, development_mode=True, workspace_id=WS, **stores)
    core.router.generate_request = functools.partial(core.router.generate_request, provider="qwen")
    core.portrait.route = lambda: {"provider": "qwen", "model": core.router.providers["qwen"].model, "external": True}
    assert core.portrait.refresh("button", "zh-TW") == {"started": True}
    core.portrait.wait(240)
    run = core.portrait.store.runs(WS)[-1]
    state = core.portrait.state()
    with capsys.disabled():
        print(json.dumps({"run": run.view(), "portrait": state["portrait"]}, ensure_ascii=False, indent=2))
    assert run.outcome == "written", run
    assert state["portrait"]["sections"]
