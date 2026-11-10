"""ADR-073 — Reflex shadow mode (R-001 → R-003).

A provider's decision is logged beside Sai's and never changes behaviour. Off
by default and under prefer_mock. Only a hash of the input is kept. Every test
uses a fake provider: none may reach TypeSafe, even with a key in the env."""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime.reflex import JevProvider, ReflexShadow, default_path
from tests.test_runtime_settings_002 import _post

TEXT = "我的 Excel 公式一直出現 #N/A，怎麼修？"


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self, choice: str = "CODING", fail: bool = False) -> None:
        self.choice, self.fail, self.calls = choice, fail, []

    def ask(self, state, questions):
        self.calls.append((state, questions))
        if self.fail:
            raise TimeoutError("slow")
        return {next(iter(questions)): {"type": "choice", "choice": self.choice, "confidence": 0.93}}


@pytest.fixture(autouse=True)
def _no_real_jev(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a test reached TypeSafe")
    monkeypatch.setattr(JevProvider, "ask", refuse)


def settings(on: bool, path: Path | None = None) -> ProviderSettingsStore:
    s = ProviderSettingsStore(path)
    if on:
        s.update_reflex(jev_shadow=True)
    return s


def shadow(on: bool = True, provider=None, **kw) -> ReflexShadow:
    return ReflexShadow(settings=settings(on), provider=provider or FakeProvider(),
                        configured=kw.pop("configured", lambda: True), **kw)


# -- switch -------------------------------------------------------------------------

def test_off_by_default_and_nothing_is_sent():
    p = FakeProvider()
    s = ReflexShadow(settings=ProviderSettingsStore(None), provider=p, configured=lambda: True)
    assert s.status()["jev_shadow"] is False and not s.active()
    assert s.model_route(TEXT, "GENERAL") is False
    s.flush()
    assert p.calls == [] and s.records == []


@pytest.mark.parametrize("kw", [{"allowed": False}, {"configured": lambda: False}])
def test_switch_on_still_needs_permission_and_a_key(kw):
    p = FakeProvider()
    s = shadow(provider=p, **kw)
    assert s.model_route(TEXT, "GENERAL") is False
    s.flush()
    assert p.calls == []


def test_setting_persists_and_rejects_non_booleans(tmp_path: Path):
    path = tmp_path / "providers.json"
    ProviderSettingsStore(path).update_reflex(jev_shadow=True)
    assert json.loads(path.read_text(encoding="utf-8"))["reflex"] == {"jev_shadow": True}
    assert ProviderSettingsStore(path).get_reflex() == {"jev_shadow": True}
    with pytest.raises(ValueError):
        ProviderSettingsStore(path).update_reflex(jev_shadow="on")


# -- records ------------------------------------------------------------------------

def test_model_route_logs_both_decisions_and_never_the_text(tmp_path: Path):
    path = tmp_path / "shadow.jsonl"
    s = shadow(provider=FakeProvider("CODING"), path=path)
    assert s.model_route(TEXT, "GENERAL", run_id="run_1") is True
    s.flush()
    rec = json.loads(path.read_text(encoding="utf-8").strip())
    assert rec["reflex_type"] == "model_route" and rec["decision"] == "CODING" and rec["baseline"] == "GENERAL"
    assert rec["agreed"] is False and rec["accepted"] is False and rec["confidence"] == 0.93
    assert rec["run_id"] == "run_1" and len(rec["input_hash"]) == 16
    assert "Excel" not in path.read_text(encoding="utf-8")


def test_evidence_maps_ledger_relations_and_skips_a_missing_quote():
    p = FakeProvider("CONTRADICTS")
    s = shadow(provider=p)
    assert s.evidence("Sales doubled.", "Sales fell 3%.", "CHALLENGES") is True
    assert s.evidence("Sales doubled.", "nothing", "QUOTE_MISMATCH") is False
    s.flush()
    assert len(p.calls) == 1 and p.calls[0][0] == {"claim": "Sales doubled.", "evidence": "Sales fell 3%."}
    assert s.records[0]["baseline"] == "CONTRADICTS" and s.records[0]["agreed"] is True


def test_provider_failure_is_a_record_not_an_error():
    s = shadow(provider=FakeProvider(fail=True))
    s.model_route(TEXT, "GENERAL")
    s.flush()
    assert s.records[0]["error"] == "TimeoutError" and s.records[0]["decision"] is None
    assert s.records[0]["agreed"] is None


def test_a_fresh_root_gets_a_shadow_file(tmp_path: Path) -> None:
    path = default_path()
    assert path.name == "shadow.jsonl" and not path.parent.exists()
    s = shadow(provider=FakeProvider("CODING"), path=path)
    assert s.model_route(TEXT, "GENERAL", run_id="run_fresh") is True
    s.flush()
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["decision"] == "CODING" and rec["accepted"] is False and "Excel" not in lines[0]


def test_a_shadow_write_failure_is_counted_and_the_worker_continues(monkeypatch, tmp_path: Path) -> None:
    import sai.runtime.reflex as rx

    def fail(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(rx, "append_jsonl_line", fail)
    s = shadow(provider=FakeProvider("CODING"), path=tmp_path / "reflex" / "shadow.jsonl")
    assert s.model_route(TEXT, "GENERAL") is True
    s.flush()
    assert s.dropped == 1 and s.records[0]["decision"] == "CODING"
    assert s.model_route(TEXT + " again", "REASONING") is True
    s.flush()
    assert s.dropped == 2 and len(s.records) == 2


def test_a_full_queue_drops_instead_of_blocking(monkeypatch):
    import sai.runtime.reflex as rx

    gate = threading.Event()

    class Slow(FakeProvider):
        def ask(self, state, questions):
            gate.wait(5)
            return super().ask(state, questions)

    monkeypatch.setattr(rx, "QUEUE_MAX", 1)
    s = shadow(provider=Slow())
    results = [s.model_route(f"{TEXT} {i}", "GENERAL") for i in range(4)]
    gate.set()
    s.flush()
    assert results[0] is True and s.dropped >= 1


# -- runtime: shadow never changes behaviour ----------------------------------------

def test_core_keeps_its_capability_and_logs_the_shadow():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    p = FakeProvider("VISUAL_DESIGN")
    core = SaiCore(prefer_mock=True, development_mode=True, reflex=shadow(provider=p))
    resp = core.handle(SaiRequest(input="Write a Python function that sorts a list."))
    core.reflex.flush()
    assert resp.run.selected_capability == "CODING"  # the regex still routes
    rec = core.reflex.records[-1]
    assert rec["decision"] == "VISUAL_DESIGN" and rec["baseline"] == "CODING" and rec["accepted"] is False


def test_prefer_mock_core_builds_an_inert_shadow():
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True)
    assert core.reflex.allowed is False and core.reflex.path is None


# -- HTTP ---------------------------------------------------------------------------

def test_http_switch(monkeypatch, tmp_path: Path):
    from sai.models.routing import ModelRouter
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    path = tmp_path / "providers.json"
    core = SaiCore(router=ModelRouter(settings=ProviderSettingsStore(path)), prefer_mock=True,
                   development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        import urllib.request

        req = urllib.request.Request(f"{base}/v1/settings/reflex", headers={"Origin": "http://localhost:5173"})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        assert body["jev_shadow"] is False and body["active"] is False

        status, body = _post(f"{base}/v1/settings/reflex", {"jev_shadow": True})
        assert status == 200 and body["jev_shadow"] is True
        assert body["active"] is False  # prefer_mock: still inert
        assert json.loads(path.read_text(encoding="utf-8"))["reflex"] == {"jev_shadow": True}

        assert body["jev_evidence_formal"] is False, "ADR-121: formal evidence is off by default"
        status, body = _post(f"{base}/v1/settings/reflex", {"jev_evidence_formal": True})
        assert status == 200 and body["jev_evidence_formal"] is True and body["jev_shadow"] is True
        assert _post(f"{base}/v1/settings/reflex", {"jev_evidence_formal": "on"})[0] == 400
        _post(f"{base}/v1/settings/reflex", {"jev_evidence_formal": False})

        assert _post(f"{base}/v1/settings/reflex", {"jev_shadow": "yes"})[0] == 400
        assert _post(f"{base}/v1/settings/reflex", {"jev_shadow": False}, origin="https://evil.example")[0] == 403
        assert "TYPESAFE" not in json.dumps(body) and "Bearer" not in json.dumps(body)
    finally:
        httpd.shutdown()
