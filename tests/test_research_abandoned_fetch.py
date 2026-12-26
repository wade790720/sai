"""A fetch the turn stopped waiting for still reads its own link, however late its thread gets to run."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sai.runtime import research as R
from tests.test_living_004b import TEXTS, FakeFetcher, _chat, _core


def test_a_fetch_whose_thread_starts_late_reads_the_link_it_was_made_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    late: list[Callable[[], Any]] = []
    real = R.ResearchCoordinator.bounded

    def bounded(self: R.ResearchCoordinator, stage: str, fn: Callable[[], Any]) -> Any:
        if stage != "fetch":
            return real(self, stage, fn)
        late.append(fn)
        raise R.Stop("TIME_BUDGET")

    monkeypatch.setattr(R.ResearchCoordinator, "bounded", bounded)
    fetcher = FakeFetcher(TEXTS)
    core = _core(tmp_path, fetcher=fetcher)
    _chat(core, "幫我研究 JEV https://alpha.example/jev https://gamma.example/doubt", "k-late-fetch")
    [fetch] = late
    fetch()
    assert fetcher.calls == ["https://alpha.example/jev"]
