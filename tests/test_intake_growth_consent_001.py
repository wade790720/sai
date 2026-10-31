"""INTAKE-GROWTH-CONSENT-001: release may carry a growth grant.

Checked consent → release with grant_id → Knowledge grows on the grant provider only.
Unchecked → still shelves; growth records grant_missing; zero model calls.

Mock providers only. No network, no keys, no paid calls. No real data/.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.knowledge.test_intake_collection import http, page, post, put
from tests.knowledge.test_lib_grant_chain_001 import CHAIN, _others_untouched, _router
from tests.test_lib_activate_growth_grant_001 import PAYLOAD, preview_and_grant


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    router = _router()
    router.providers["qwen"].reply = json.dumps(PAYLOAD)
    core.router = core.growth.router = core.library_reorg.router = router
    core.growth.enabled = True
    yield core, base, router
    httpd.shutdown()


def _stage_open(base: str, files: dict[str, str]) -> tuple[str, list[str]]:
    """Upload and inventory only (release waits for the Owner grant choice)."""
    status, body = post(base, "/v1/collections", {"name": "consent"})
    cid = body["collection"]["id"]
    assert status == 201
    for path, title in files.items():
        assert put(base, cid, path, page(title, f"{title} 是一個可重複使用的原則"))[0] == 201
    status, body = post(base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200
    run_ids = [i["run_id"] for i in body["collection"]["items"] if i.get("run_id") and i.get("route") == "knowledge"]
    assert run_ids
    return cid, run_ids


def test_release_without_grant_shelves_and_records_grant_missing(server) -> None:
    _core, base, router = server
    cid, run_ids = _stage_open(base, {"A/a.html": "甲", "B/b.html": "乙"})

    status, body = post(base, f"/v1/collections/{cid}/release", {})

    assert status == 200
    assert len(body["activated"]) == 2
    assert [(g["ran"], g["no_change_reason"]) for g in body["growth"]] == [
        (False, "grant_missing"),
        (False, "grant_missing"),
    ]
    assert router.providers["qwen"].calls == []
    assert router.providers["mock"].calls == []
    _others_untouched(router)


def test_release_with_grant_grows_only_on_the_consented_provider(server) -> None:
    _core, base, router = server
    cid, run_ids = _stage_open(base, {"A/a.html": "甲", "B/b.html": "乙"})
    grant = preview_and_grant(base, run_ids)
    assert grant["provider"] == "qwen" and grant["chain"] == CHAIN

    status, body = post(base, f"/v1/collections/{cid}/release", {"grant_id": grant["id"]})

    assert status == 200
    assert len(body["activated"]) == 2
    assert all(g["ran"] is True for g in body["growth"])
    assert set(g["run_id"] for g in body["growth"]) == set(run_ids)
    assert router.providers["qwen"].calls == ["qwen-a", "qwen-a"]
    _others_untouched(router)
