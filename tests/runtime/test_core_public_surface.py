"""CORE-SPLIT-001: moving code out of SaiCore must not change what callers see.

The server, the CLI and the tests call these names on SaiCore. If a split step
drops or renames one, this test fails. Add a name here only on purpose.
"""

from sai.runtime.core import SaiCore
from sai.runtime.research_service import ResearchService

PUBLIC = {
    "chat",
    "delete_thread",
    "get_events_for_run",
    "get_outcome",
    "get_thread",
    "handle",
    "job_events",
    "key_resolver",
    "list_thread_messages",
    "list_threads",
    "note_event",
    "note_job",
    "open_thread",
    "recent_events",
    "record_outcome",
    "research_cancel",
    "research_claim_preview",
    "research_claim_propose",
    "run_post_turn_cognition",
    "run_summary",
    "run_workspace_id",
    "safe_status",
    "search_status",
    "set_standing_consent",
    "staging_run_visible",
    "standing_receipt",
    "together",
    "turn_status",
    "update_thread",
    "watch_jobs",
}

RESEARCH_FORWARDERS = {
    "search_status", "standing_receipt", "set_standing_consent",
    "research_cancel", "research_claim_preview", "research_claim_propose",
}


def test_saicore_public_methods_unchanged():
    now = {n for n, v in vars(SaiCore).items() if callable(v) and not n.startswith("_")}
    assert now == PUBLIC


def test_research_forwarders_reach_the_service():
    for name in RESEARCH_FORWARDERS:
        assert callable(getattr(ResearchService, name)), name
