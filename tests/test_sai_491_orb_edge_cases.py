"""The orb reminds only of a job that really ended, and says how it ended."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import pytest

from tests.knowledge.test_instagram_import import make_zip
from tests.knowledge.test_library_jobs import _feed, _html
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http
from tests.test_sai_474_job_events import _staged

pytestmark = pytest.mark.quick

JSON = {"Content-Type": "application/json"}


def _ended(core) -> list[tuple[str, str]]:
    return [(e["safe_metadata"]["job"], e["safe_metadata"]["result"]) for e in core.job_events()]


def test_an_organise_cut_off_by_a_restart_while_its_request_was_out_is_reported_failed(tmp_path: Path) -> None:
    httpd, core, _base = _serve(tmp_path)
    try:
        _staged(core)
        jobs, reorg = core.library_jobs, core.library_reorg
        view = reorg.preview()
        grant = jobs.grant(consent={"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]})
        job = jobs.create(grant["id"])
        jobs._save(job, state="RUNNING", batches=[{**b, "status": "sent"} for b in job["batches"]])
        assert jobs.recover() == [job["id"]]
        assert jobs.get(job["id"])["state"] == "PARTIAL"
        assert _ended(core) == [("reorganise", "failed")]
    finally:
        httpd.shutdown()


def test_an_import_with_nothing_to_shelve_reminds_of_nothing(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        # First run's import: an Instagram export, whose posts all go to Personal Context.
        _s, body = http("POST", f"{base}/v1/collections", json.dumps({"name": "ig"}).encode(), JSON)
        cid = body["collection"]["id"]
        status, _b = http("POST", f"{base}/v1/attachments", make_zip(only=("posts_1.json",)), {
            "Content-Type": "application/octet-stream", "X-Sai-Collection": cid,
            "X-Sai-Path": urllib.parse.quote("instagram.zip"), "X-Sai-Source": "instagram"})
        assert status == 201
        status, _b = http("POST", f"{base}/v1/collections/{cid}/release", b"{}", JSON)
        assert status == 200
        status, _b = http("POST", f"{base}/v1/collections/{cid}/release", b"{}", JSON)  # again: nothing left
        assert status == 200
        assert _ended(core) == []

        ws = core.workspace_id
        cid = core.collections.create(ws, "c")["id"]
        core.collections.add_file(cid, ws, "d/a.html", _feed(_html("a", "a note")))
        status, _b = http("POST", f"{base}/v1/collections/{cid}/release", b"{}", JSON)
        assert status == 200
        assert _ended(core) == [("import", "done")]  # an import that shelved a file still reminds
    finally:
        httpd.shutdown()
