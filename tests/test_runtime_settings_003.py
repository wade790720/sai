"""RUNTIME-SETTINGS-003: YouTube auto-transcript as a Settings toggle."""

from __future__ import annotations

import json
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from sai.models.provider_settings import ProviderSettingsStore
from sai.runtime import read_now as rn
from sai.runtime.read_now import METADATA_ONLY, READ, ReadNowService, ReadNowStore
from tests.test_runtime_settings_002 import _post

VIDEO = "dQw4w9WgXcQ"
URL = f"https://www.youtube.com/watch?v={VIDEO}"
ROOT = Path(__file__).resolve().parents[1]


class FakeGemini:
    calls: ClassVar[list[str]] = []

    def __init__(self, model: str, timeout: float) -> None:
        self.model = model

    def configured(self) -> bool:
        return True

    def fetch(self, video_id: str):
        FakeGemini.calls.append(video_id)
        return SimpleNamespace(
            text="model transcript of the video", method=SimpleNamespace(value="GEMINI_YOUTUBE"),
            authority=SimpleNamespace(value="MODEL_DERIVED"), timestamp_policy="NONE",
            completeness="UNKNOWN", generated_by=self.model, generated_at="2026-09-25T00:00:00Z",
        )


@pytest.fixture(autouse=True)
def fake_gemini(monkeypatch):
    from sai.connectors.youtube import gemini

    FakeGemini.calls = []
    monkeypatch.setattr(gemini, "GeminiTranscriptProvider", FakeGemini)


def _meta(video_id: str):
    return SimpleNamespace(title="A public video", channel_name="Some channel", warnings=[])


def _service(on: bool, imported=None) -> ReadNowService:
    return ReadNowService(model_transcript=on, youtube_metadata=_meta,
                          transcript_lookup=lambda vid: imported, store=ReadNowStore(persist=False))


def test_default_is_on(tmp_path: Path) -> None:
    assert rn.youtube_transcript_setting(ProviderSettingsStore(), config={}) == (True, "default")


def test_config_off_stays_off_and_saved_setting_wins(tmp_path: Path) -> None:
    store = ProviderSettingsStore(tmp_path / "providers.json")
    assert rn.youtube_transcript_setting(store, config={"youtube_model_transcript": False}) == (False, "config")
    store.update_read_now(youtube_model_transcript=True)
    assert rn.youtube_transcript_setting(store, config={"youtube_model_transcript": False}) == (True, "settings")


def test_saved_off_survives_restart_and_leaves_providers_alone(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    store = ProviderSettingsStore(path)
    store.update("qwen", model="qwen-plus", enabled=True)
    store.update_read_now(youtube_model_transcript=False)
    reloaded = ProviderSettingsStore(path)
    assert rn.youtube_transcript_setting(reloaded, config={}) == (False, "settings")
    assert reloaded.get("qwen") == {"model": "qwen-plus", "enabled": True}
    reloaded.update("openai", enabled=False)
    assert rn.youtube_transcript_setting(ProviderSettingsStore(path), config={}) == (False, "settings")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert set(raw) == {"workspace_id", "providers", "read_now"}
    with pytest.raises(ValueError):
        store.update_read_now(youtube_model_transcript=json.loads('"yes"'))


def test_off_blocks_new_transcription_and_falls_back_to_metadata() -> None:
    src = _service(False).read(URL)
    assert src.status == METADATA_ONLY and src.failure_code == "NO_TRANSCRIPT"
    assert src.text in (None, "") and src.title == "A public video"
    assert FakeGemini.calls == []


def test_on_uses_the_existing_path_once_then_reuses_the_cache() -> None:
    svc = _service(True)
    first = svc.read(URL)
    assert first.status == READ and first.authority == "MODEL_DERIVED"
    again = svc.read(URL)
    assert again.status == READ and FakeGemini.calls == [VIDEO]


def test_off_still_reuses_imported_and_cached_transcripts() -> None:
    imported = {"text": "the person's own transcript", "method": "MANUAL_IMPORT", "authority": "USER_SUPPLIED",
                "variant": None, "import_run_id": "r1", "timestamp_policy": "NONE", "completeness": "UNKNOWN"}
    src = _service(False, imported=imported).read(URL)
    assert src.status == READ and src.authority == "USER_SUPPLIED"
    svc = _service(True)
    svc.read(URL)
    svc.model_transcript = False
    assert svc.read(URL).status == READ and FakeGemini.calls == [VIDEO]


def test_on_is_not_blanket_egress_a_passing_mention_reads_nothing() -> None:
    svc = _service(True)
    intent = svc.detect(f"朋友昨天傳了 {URL} 給我，你覺得週末要去爬山還是露營？")
    assert intent.reason == "MENTION" and not intent.should_read
    assert FakeGemini.calls == []


def test_http_toggle_persists_and_the_live_runtime_observes_it(monkeypatch, tmp_path: Path) -> None:
    from sai.models.routing import ModelRouter
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    path = tmp_path / "providers.json"
    router = ModelRouter(settings=ProviderSettingsStore(path))
    router.settings.update("qwen", model="qwen-plus")
    before_keys = {k: v for k, v in os.environ.items() if "KEY" in k}
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    assert core.read_now.model_transcript is True
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        import urllib.request

        req = urllib.request.Request(f"{base}/v1/settings/read-now", headers={"Origin": "http://localhost:5173"})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        assert body["youtube_model_transcript"] is True and body["source"] in ("default", "config")

        status, body = _post(f"{base}/v1/settings/read-now", {"youtube_model_transcript": False})
        assert status == 200 and body["youtube_model_transcript"] is False and body["source"] == "settings"
        assert core.read_now.model_transcript is False
        assert json.loads(path.read_text(encoding="utf-8"))["read_now"] == {"youtube_model_transcript": False}
        assert router.settings.get("qwen") == {"model": "qwen-plus"}

        status, _ = _post(f"{base}/v1/settings/read-now", {"youtube_model_transcript": True},
                          origin="https://evil.example")
        assert status == 403 and core.read_now.model_transcript is False
        status, _ = _post(f"{base}/v1/settings/read-now", {"youtube_model_transcript": "on"})
        assert status == 400 and core.read_now.model_transcript is False
        assert "key" not in json.dumps(body).lower()
    finally:
        httpd.shutdown()
    assert {k: v for k, v in os.environ.items() if "KEY" in k} == before_keys

    restarted = SaiCore(router=ModelRouter(settings=ProviderSettingsStore(path)), prefer_mock=False,
                        development_mode=True, growth_enabled=False)
    assert restarted.read_now.model_transcript is False


def test_bilingual_copy_says_what_the_setting_sends_and_costs() -> None:
    for loc, words in (("zh-TW", ("模型", "聲音", "費用")), ("en", ("model", "audio", "cost money"))):
        setup = json.loads((ROOT / "ui" / "src" / "locales" / loc / "saiSetup.json").read_text(encoding="utf-8"))
        lead = setup["outbound"]["ytLead"]
        assert all(word in lead for word in words), lead
        assert "youtube_model_transcript" not in lead
    page = (ROOT / "ui" / "src" / "features" / "sai-home" / "settings" / "OutboundSwitches.tsx").read_text(encoding="utf-8")
    assert "<Switch checked={on}" in page
    switch = (ROOT / "ui" / "src" / "components" / "Switch.tsx").read_text(encoding="utf-8")
    assert 'role="switch"' in switch and "aria-checked" in switch


def test_a_workspace_reads_only_its_own_imported_transcript() -> None:
    from sai.connectors.cache import ConnectorCache
    from sai.runtime.read_now import cached_transcript

    other = ConnectorCache("youtube", workspace_id="workspace.other")
    path = other.content_path(VIDEO)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("their transcript", encoding="utf-8")
    other.record(VIDEO, {"transcript_method": "MANUAL_IMPORT", "run_id": "r1"})

    assert cached_transcript(VIDEO) is None
    assert (cached_transcript(VIDEO, workspace_id="workspace.other") or {}).get("path") == path
