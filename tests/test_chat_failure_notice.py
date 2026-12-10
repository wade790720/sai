"""SAI-581: a turn no model could answer keeps its error code on the saved message, never the provider's text."""

from __future__ import annotations

from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from tests.test_model_chain_001 import router


def test_a_failed_turn_saves_its_error_code_and_no_provider_text():
    every = {"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED", "qwen-c": "QUOTA_EXHAUSTED"}
    r = router({"qwen": every, "local_openai_compatible": {"l1": "QUOTA_EXHAUSTED"}})
    r.providers.pop("mock")
    core = SaiCore(router=r, prefer_mock=False, development_mode=False, growth_enabled=False)

    key = "ctid_0581-fail"
    response, thread = core.chat(SaiRequest(input="hello"), client_turn_id=key)

    assert (response.status, response.text, response.metadata["error_code"]) == ("error", "", "QUOTA_EXHAUSTED")
    assistant = [m for m in core.open_thread(thread["id"])["messages"] if m["role"] == "ASSISTANT"][-1]
    assert assistant["content"] == ""
    assert (assistant["metadata"]["status"], assistant["metadata"]["error_code"]) == ("error", "QUOTA_EXHAUSTED")
    assert "from qwen" not in str(assistant["metadata"])
    again, _ = core.chat(SaiRequest(input="hello"), client_turn_id=key)
    assert (again.run_id, again.status, again.text) == (response.run_id, "error", "")
    assert again.metadata["error_code"] == "QUOTA_EXHAUSTED" and again.metadata["turn"]["replayed"] is True
