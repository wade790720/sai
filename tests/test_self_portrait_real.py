"""ADR-120: one real-model run of 「Sai 認識的你」 on the Settings provider order. Runs only with SAI_TEST_REAL_PROVIDERS=1."""

from __future__ import annotations

import json

import pytest

from sai.runtime.core import SaiCore
from tests import test_self_portrait as portrait_fixtures
from tests.test_self_portrait import WS, item, say

stores = portrait_fixtures.stores


@pytest.mark.real_provider
def test_the_configured_order_writes_a_cited_article(stores, capsys):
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
    if core.portrait.route() is None:
        pytest.skip("no provider in the Settings order can answer")
    assert core.portrait.refresh("button", "zh-TW") == {"started": True}
    core.portrait.wait(240)
    run = core.portrait.store.runs(WS)[-1]
    state = core.portrait.state()
    with capsys.disabled():
        print(json.dumps({"run": run.view(), "portrait": state["portrait"]}, ensure_ascii=False, indent=2))
    assert run.outcome == "written", run
    assert state["portrait"]["sections"]
