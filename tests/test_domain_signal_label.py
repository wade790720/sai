"""A signal label is one label however its letters are encoded, as a region label already is."""

from __future__ import annotations

from sai.runtime.domain_candidate import normalize_label
from sai.runtime.domain_signal import DomainSignalStore

WS = "workspace.local-default"


def test_full_width_and_half_width_spellings_are_one_signal() -> None:
    signals = DomainSignalStore(persist=False)
    first = signals.record(workspace_id=WS, label="ＡＩ 工具", run_id="run_1")
    second = signals.record(workspace_id=WS, label="AI 工具", run_id="run_2")

    assert normalize_label("ＡＩ 工具") == normalize_label("AI 工具")
    assert second.id == first.id and second.observed_count == 2 and second.source_run_ids == ["run_1", "run_2"]
    found = signals.find_by_label(workspace_id=WS, label="ａｉ  工具")
    assert found is not None and found.id == first.id
