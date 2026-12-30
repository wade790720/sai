"""The steps of an answer name the items about the person that it used, as they are called now."""

from __future__ import annotations

from pathlib import Path

from sai.runtime.schema import SaiRequest
from tests.knowledge.test_intake_collection import http
from tests.test_audit_corr_001 import _serve


def test_the_summary_of_a_run_names_each_item_it_used_until_the_person_takes_it_away(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        store = core.personal_context
        made = [
            store.create(category="LANGUAGE", title=title, content="x", workspace_id=core.workspace_id)
            for title in ("甲", "乙")
        ]
        untitled = store.create(
            category="CONSTRAINT", title="", content="對花生過敏。\n" * 8, workspace_id=core.workspace_id
        )
        run_id = core.handle(SaiRequest(input="你好")).run_id

        def names() -> dict[str, str | None]:
            summary = http("GET", f"{base}/v1/runs/{run_id}/summary")[1]["summary"]
            return dict(zip(summary["personal_context_used"], summary["personal_context_titles"], strict=True))

        shown = names()
        short = shown.pop(untitled.id)
        assert short and short.startswith("對花生過敏。") and len(short) <= 40 and "\n" not in short
        assert shown and shown == {i.id: i.title for i in made if i.id in shown}
        first = next(iter(shown))
        store.deactivate(first)
        assert names() == {**shown, first: None, untitled.id: short}
        assert "personal_context_titles" not in str(core.get_events_for_run(run_id))
    finally:
        httpd.shutdown()
