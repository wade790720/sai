"""WORLD-UI-003 — the one backend change behind Home's runtime circuit.

GET /v1/cognition/jobs?run_id=… returns the (at most one) cognition job
for a turn, so a replay or a reload can pair a message's run_id with its
background cognition without scanning a recent-jobs window. The job view is
the existing to_summary_dict(): no user/assistant text leaks through it.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from tests.test_audit_corr_001 import _serve


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_cognition_jobs_filter_by_run_id(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        mine = core.cognition_jobs.enqueue(
            run_id="run_a",
            thread_id="t1",
            workspace_id=core.workspace_id,
            universe_id="u",
            user_text="private user words",
            assistant_text="private answer words",
        )
        core.cognition_jobs.enqueue(
            run_id="run_b",
            thread_id="t1",
            workspace_id=core.workspace_id,
            universe_id="u",
            user_text="x",
            assistant_text="y",
        )

        data = _get(f"{base}/v1/cognition/jobs?run_id=run_a")
        assert data["ok"] is True and data["count"] == 1
        job = data["jobs"][0]
        assert job["id"] == mine.id and job["run_id"] == "run_a"
        assert "phases" in job and "status" in job
        # the summary view never carries the turn's text
        assert "user_text" not in job and "assistant_text" not in job
        assert "private" not in json.dumps(job)

        none = _get(f"{base}/v1/cognition/jobs?run_id=run_missing")
        assert none == {"ok": True, "count": 0, "jobs": []}

        # the unfiltered listing is unchanged
        listed = _get(f"{base}/v1/cognition/jobs?limit=5")
        assert listed["count"] == 2
    finally:
        httpd.shutdown()
