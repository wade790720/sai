"""SAI-620 S18 and S20, SAI-621 F4 and F5: request edges that answered 500, overshot a budget or called out for anyone."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.knowledge import archive_export
from sai.models import model_catalog
from sai.runtime.core import SaiCore
from sai.runtime.routes import settings as settings_routes
from tests.knowledge.test_archive_export import _open
from tests.test_excerpts_m2 import _body, _call, _thread
from tests.test_reset_context_workspace import _serve
from tests.test_runtime_chat_003a import code_of, svc

UI = "http://localhost:5173"
HUGE = "9" * 4301


def test_parallel_uploads_never_overshoot_the_blob_budget(tmp_path: Path) -> None:
    service = svc(tmp_path, blob_budget_bytes=100)
    go = threading.Event()
    entered: list[int] = []
    results: list[str] = []

    def upload(n: int) -> None:
        data = (f"note {n} " + "x" * 40).encode()

        def stream(sink):
            entered.append(n)
            go.wait(5)
            sink(data)
            return len(data)

        try:
            service.upload(stream, declared_length=len(data), filename=f"{n}.txt", workspace_id="ws")
            results.append("ok")
        except Exception as exc:
            results.append(getattr(exc, "code", repr(exc)))

    threads = [threading.Thread(target=upload, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + 5
    while len(entered) + len(results) < 4 and time.monotonic() < deadline:
        time.sleep(0.01)
    go.set()
    for t in threads:
        t.join(10)

    assert sorted(results) == ["attachment_storage_full", "attachment_storage_full", "ok", "ok"], results
    assert service.lifecycle.live_blob_bytes() <= 100
    assert service._reserved == 0, "a finished upload still holds its reservation"
    assert (
        code_of(lambda: service.upload(lambda sink: 0, declared_length=200, filename="big.txt", workspace_id="ws"))
        == "attachment_storage_full"
    )


@pytest.fixture()
def base(monkeypatch, tmp_path: Path):
    from sai.runtime.excerpts import ExcerptStore

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
    )
    httpd, url = _serve(monkeypatch, core)
    try:
        yield url, core
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize(
    "path,error",
    [
        (f"/v1/events?limit={HUGE}", "invalid_limit"),
        (f"/v1/events?limit=-{HUGE}", "invalid_limit"),
        (f"/v1/highlights?limit={HUGE}", "invalid_limit"),
    ],
    ids=["events", "events-negative", "highlights"],
)
def test_a_huge_number_in_the_query_is_a_400(base, path, error) -> None:
    assert _call("GET", base[0] + path) == (400, {"ok": False, "error": error})


def test_a_huge_expected_revision_is_a_400(base) -> None:
    url, core = base
    thread_id, message_id, _ = _thread(core)
    status, made = _call("POST", f"{url}/v1/highlights", _body(thread_id, message_id))
    assert status == 201
    status, body = _call("DELETE", f"{url}/v1/highlights/{made['excerpt']['id']}?expected_revision={HUGE}")
    assert (status, body["error"]) == (400, "expected_revision_required")


@pytest.mark.parametrize(
    "path,body,field",
    [
        ("/v1/chat", {"input": "hi", "metadata": "abc"}, "metadata"),
        ("/v1/chat", {"input": "hi", "metadata": [["a", "b"]]}, "metadata"),
        (
            "/v1/chat",
            {"input": "hi", "selected_context": {"type": "t", "id": "i", "label": "l", "metadata": "x"}},
            "selected_context.metadata",
        ),
        ("/v1/runs/run_missing/outcome", {"metadata": "abc"}, "metadata"),
    ],
)
def test_metadata_that_is_not_an_object_is_a_400_naming_the_field(base, path, body, field) -> None:
    assert _call("POST", base[0] + path, body) == (400, {"ok": False, "error": "invalid_metadata", "field": field})


@pytest.fixture()
def models(monkeypatch, tmp_path: Path):
    calls: list[str] = []

    def list_models() -> list[str]:
        calls.append("fetch")
        return ["m1", "m2"]

    provider = SimpleNamespace(name="groq", model="m1", list_models=list_models)
    monkeypatch.setattr(settings_routes, "_MODEL_CATALOG", model_catalog.ModelCatalog())
    core = SaiCore(prefer_mock=True, development_mode=True)
    core.router.providers["groq"] = provider
    httpd, url = _serve(monkeypatch, core)
    try:
        yield url + "/v1/providers/groq/models", calls
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_cold_model_list_is_fetched_only_for_the_ui(models) -> None:
    url, calls = models
    assert _call("GET", url, origin="https://evil.example")[0] == 403
    assert _call("GET", url, origin=None)[0] == 403
    assert calls == []
    status, body = _call("GET", url)
    assert (status, body["models"], calls) == (200, ["m1", "m2"], ["fetch"])


def test_a_cached_model_list_stays_free_for_any_caller(models) -> None:
    url, calls = models
    assert _call("GET", url)[0] == 200
    status, body = _call("GET", url, origin=None)
    assert (status, body["models"], calls) == (200, ["m1", "m2"], ["fetch"])
    assert _call("GET", url + "?refresh=1", origin=None)[0] == 403
    assert calls == ["fetch"]


def test_a_status_read_waits_for_a_ledger_write_in_progress(tmp_path: Path, monkeypatch) -> None:
    """On Windows a read beside os.replace raises PermissionError, which reached /v1/library/archive as a 500."""
    monkeypatch.setattr(archive_export, "default_archive_path", lambda: tmp_path / "never")
    _library, export, _ = _open(tmp_path)
    export.update(path=str(tmp_path / "first"), enabled=False)
    real = archive_export._replace_durably
    seen: dict = {}

    def slow(tmp, data, dest):
        reader = threading.Thread(target=lambda: seen.setdefault("status", export.status()))
        reader.start()
        reader.join(0.3)
        seen["read_during_write"] = not reader.is_alive()
        real(tmp, data, dest)
        reader.join(5)

    monkeypatch.setattr(archive_export, "_replace_durably", slow)
    export.update(path=str(tmp_path / "second"))
    assert seen["read_during_write"] is False
    assert Path(seen["status"]["path"]).name == "second"
    assert not (tmp_path / "never").exists()
