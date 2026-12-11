"""Two values mypy reported as possibly None that are None at run time."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from sai.runtime.publisher import publisher_domain
from sai.runtime.research import independence_group
from tests.test_audit_corr_001 import _serve


def test_a_link_without_a_host_has_no_publisher() -> None:
    assert publisher_domain("http:///page") == ""
    assert independence_group({"read_now": True, "url": "file:///notes.txt"}) == "web:"


def test_retry_of_a_job_gone_before_requeue_is_not_found(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        job = core.cognition_jobs.enqueue(
            run_id="run_a",
            thread_id="t1",
            workspace_id=core.workspace_id,
            universe_id="u",
            user_text="x",
            assistant_text="y",
        )
        core.cognition_jobs.mark_failed(job.id, error_class="X", error_message="boom", terminal=True)
        # A world reset that reloads the job store between the route's get and its requeue.
        core.cognition_jobs.requeue_pending = lambda job_id, **_: None
        req = urllib.request.Request(
            f"{base}/v1/cognition/jobs/{job.id}/retry",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json", "Origin": base},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                status, body = resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            status, body = exc.code, json.loads(exc.read() or b"{}")
        assert (status, body) == (404, {"ok": False, "error": "not_found"})
    finally:
        httpd.shutdown()
