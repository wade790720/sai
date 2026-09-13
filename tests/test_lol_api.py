"""Tests for LOL API fallback."""

from sai.perception.api import fetch_lol_live_client_data, summarize_lol_data


def test_lol_fallback_does_not_crash():
    data = fetch_lol_live_client_data(
        url="https://127.0.0.1:2999/liveclientdata/allgamedata",
        timeout=0.3,
        use_mock_fallback=True,
    )
    assert "_source" in data
    summary = summarize_lol_data(data)
    assert "available" in summary
    # Either live or mock fallback should still summarize
    if summary["available"]:
        assert summary.get("source") in ("live", "mock_fallback", "unknown")
