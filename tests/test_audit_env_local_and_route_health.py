"""Revoke/save find every .env.local spelling python-dotenv reads; route health survives threads; redact covers every stored key."""
import threading

import pytest

from sai.models import secrets
from sai.models.route_health import RouteHealth

SPELLINGS = [
    "SAI_TEST_KEY=synthetic-old-value",
    "SAI_TEST_KEY = synthetic-old-value",
    "export SAI_TEST_KEY=synthetic-old-value",
    "export SAI_TEST_KEY = synthetic-old-value",
    "   SAI_TEST_KEY=synthetic-old-value",
    "\tSAI_TEST_KEY =synthetic-old-value",
]
KEEP = ["# SAI_TEST_KEY=commented-out", "SAI_TEST_KEY_OLD=synthetic-keep", "OTHER=1"]


@pytest.fixture()
def env_root(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.delenv("SAI_TEST_KEY", raising=False)
    monkeypatch.delenv("SAI_TEST_KEY_OLD", raising=False)
    monkeypatch.delenv("OTHER", raising=False)
    yield tmp_path
    secrets.reset_dotenv_cache_for_tests()


def _write(root, line):
    (root / ".env.local").write_text("\n".join([KEEP[0], line, KEEP[1], KEEP[2]]) + "\n", encoding="utf-8")


@pytest.mark.parametrize("line", SPELLINGS)
def test_revoke_removes_every_spelling(env_root, line):
    _write(env_root, line)
    secrets.reset_dotenv_cache_for_tests()
    secrets.load_dotenv_once(force=True)
    assert secrets.get_api_key("SAI_TEST_KEY") == "synthetic-old-value"

    secrets.remove_env_local("SAI_TEST_KEY")

    assert (env_root / ".env.local").read_text("utf-8").splitlines() == KEEP
    secrets.reset_dotenv_cache_for_tests()
    secrets.load_dotenv_once(force=True)
    assert secrets.get_api_key("SAI_TEST_KEY") is None
    assert secrets.get_api_key("SAI_TEST_KEY_OLD") == "synthetic-keep"


@pytest.mark.parametrize("line", SPELLINGS)
def test_save_replaces_every_spelling(env_root, line):
    _write(env_root, line)
    secrets.upsert_env_local("SAI_TEST_KEY", "synthetic-new-value")
    lines = (env_root / ".env.local").read_text("utf-8").splitlines()
    assert lines == [KEEP[0], "SAI_TEST_KEY=synthetic-new-value", KEEP[1], KEEP[2]]


def test_route_health_new_route_during_save_never_raises(tmp_path, monkeypatch):
    """A second thread adds a route while the first is serializing the file.

    Before the fix the insert ran outside the lock, so the save loop met a dict that changed size and raised.
    After it the insert waits for the lock; the saver's bounded wait times out and nothing raises.
    """
    import sai.models.route_health as rh

    health = RouteHealth(path=tmp_path / "route_health.json")
    health.record_success("p", "seed", 1.0)
    in_save, inserted = threading.Event(), threading.Event()
    real_asdict = rh.asdict

    def slow_asdict(obj):
        if threading.current_thread().name == "saver" and not in_save.is_set():
            in_save.set()
            inserted.wait(0.5)
        return real_asdict(obj)

    monkeypatch.setattr(rh, "asdict", slow_asdict)
    errors: list[BaseException] = []

    def run(fn):
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 — the test is that nothing escapes
            errors.append(exc)

    saver = threading.Thread(target=run, args=(lambda: health.record_success("p", "seed", 2.0),), name="saver")
    saver.start()
    assert in_save.wait(5)
    adder = threading.Thread(target=run, args=(lambda: (health.record_success("p", "new", 1.0), inserted.set()),))
    adder.start()
    saver.join(5)
    adder.join(5)
    assert errors == []
    assert {r["model"] for r in RouteHealth(path=tmp_path / "route_health.json").snapshot()} == {"seed", "new"}


def test_route_health_concurrent_records_never_raise(tmp_path):
    health = RouteHealth(path=tmp_path / "route_health.json")
    errors: list[BaseException] = []
    start = threading.Barrier(4)

    def worker(n):
        try:
            start.wait(5)
            for i in range(40):
                health.record_success("p", f"m{n}-{i}", 1.0)
                health.record_failure("p", f"f{n}-{i}", code="NETWORK")
                health.snapshot()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    assert len(RouteHealth(path=tmp_path / "route_health.json").snapshot()) == 4 * 40 * 2


def test_route_health_save_failure_never_fails_caller(tmp_path, monkeypatch):
    health = RouteHealth(path=tmp_path / "route_health.json")
    monkeypatch.setattr("sai.models.route_health.json.dumps", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    health.record_success("p", "m", 1.0)
    assert health.get("p", "m").last_success_at is not None


@pytest.mark.parametrize("name", ["GEMINI_API_KEY", "YOUTUBE_API_KEY", "NOTION_TOKEN"])
def test_redact_covers_stored_keys(monkeypatch, name):
    monkeypatch.setenv(name, "synthetic-secret-1234")
    out = secrets.redact("GET https://example.test/v3/videos?key=synthetic-secret-1234")
    assert "synthetic-secret-1234" not in out
