"""A title of spaces only shows the name that one without a title has."""

from __future__ import annotations

import json
from pathlib import Path

from sai.runtime.conversation import ConversationStore
from sai.runtime.schema import SaiRequest
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http


def test_a_stored_conversation_with_a_blank_title_has_none(tmp_path: Path) -> None:
    store = ConversationStore(persist=True, persist_dir=tmp_path)
    assert store.create_thread(title=" \t ").title == "New conversation"
    row = json.loads(store._threads_file().read_text(encoding="utf-8").splitlines()[0])
    store._threads_file().write_text(json.dumps({**row, "title": "  \u3000 "}) + "\n", encoding="utf-8")
    [thread] = ConversationStore(persist=True, persist_dir=tmp_path).list_threads()
    assert thread.title == ""


def test_an_answer_names_an_item_with_a_blank_title_by_its_content(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        item = core.personal_context.create(
            category="CONSTRAINT", title="   ", content="對花生過敏。", workspace_id=core.workspace_id
        )
        run_id = core.handle(SaiRequest(input="你好")).run_id
        summary = http("GET", f"{base}/v1/runs/{run_id}/summary")[1]["summary"]
    finally:
        httpd.shutdown()
    used = dict(zip(summary["personal_context_used"], summary["personal_context_titles"], strict=True))
    assert used[item.id] == "對花生過敏。"
