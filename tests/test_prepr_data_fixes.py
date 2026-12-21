"""Pre-PR data/architecture review fixes: provider settings writes, old outcome rows."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime.outcome import OutcomeStore


def test_provider_settings_concurrent_writes_leave_valid_json(tmp_path: Path):
    path = tmp_path / "settings" / "provider_settings.json"
    store = ProviderSettingsStore(path)
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            for i in range(25):
                store.update_research_search(workspace_id=f"ws{n}-{i}", allowed=True)
                store.update_read_now(youtube_model_transcript=bool(i % 2))
        except BaseException as err:
            errors.append(err)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["research_search"]["workspaces"]) == 200
    assert list(path.parent.iterdir()) == [path]
    assert ProviderSettingsStore(path).research_search_allowed("ws7-24")


def test_old_outcome_rows_load_as_run(tmp_path):
    path = tmp_path / "outcomes.jsonl"
    path.write_text(
        json.dumps({"id": "out_old", "run_id": "run_1", "created_at": "2026-01-01", "outcome_type": "SUCCESS"}) + "\n",
        encoding="utf-8",
    )
    store = OutcomeStore(persist=True, persist_dir=tmp_path)
    rec = store.get("out_old")
    assert rec.origin == "RUN" and rec.review_id is None
    assert store.get_latest_for_run("run_1").id == "out_old"
