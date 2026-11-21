"""CORE-SPLIT-001: moving code out of SaiCore must not change what callers see.

The server, the CLI and the tests call these names on SaiCore. If a split step
drops or renames one, this test fails. Add a name here only on purpose.
"""

from sai.runtime.core import SaiCore
from sai.runtime.research_service import ResearchService

PUBLIC = {
    "activity_year", "answer_daily_recall", "attention_summary", "chat", "clear_session",
    "cognitive_home_state", "confirm_memory", "create_excerpt", "create_procedure_candidate",
    "daily_draft", "daily_recall", "daily_review_case", "daily_sources", "daily_view",
    "delete_thread", "excerpt_view", "get_events_for_run", "get_outcome", "get_proposal",
    "get_review", "get_thread", "handle", "job_events", "key_resolver", "list_outcomes", "list_proposals", "list_runs",
    "list_thread_messages", "list_threads", "memory_list", "new_thread", "north_star",
    "note_event", "note_job", "open_thread", "read_source", "recent_events", "record_outcome",
    "record_review_outcome", "research_cancel", "research_claim_preview",
    "research_claim_propose", "run_post_turn_cognition", "run_self_review", "run_summary",
    "run_workspace_id", "safe_status", "save_daily_plan", "save_daily_review", "search_status",
    "set_daily_item_done", "set_standing_consent", "skill_create", "skill_draft", "skill_import",
    "skill_trial", "staging_run_visible", "standing_receipt", "suggest_excerpt", "together", "turn_status",
    "update_excerpt", "update_proposal_status", "update_thread", "watch_jobs",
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
