"""The Sai domain import script: manifest checks, the secret stop, and a rerun that adds nothing.

The runtime is a real loopback server on temp stores. Files are fixtures; the real home directory is never read.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.quick

_SPEC = importlib.util.spec_from_file_location(
    "import_sai_domain", Path(__file__).resolve().parent.parent / "scripts" / "import_sai_domain.py")
imp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(imp)

UNUSED_PORT = "1"  # a request to it would raise, so a pass proves nothing was sent
BODIES = {
    "strategy.md": ("商業策略", "# 策略\n\n長期護城河來自使用者自己的資料。護城河 MOATTOKEN4410。\n"),
    "pricing.md": ("商業策略", "# 定價\n\n訂閱定價分三級。\n"),
    "architecture.md": ("整體架構", "# 架構\n\n資料各自存放在自己的邊界內。\n"),
    # The triage reads a plan in the name and a first-person voice as Personal; the manifest decides.
    "home/plan.md": ("開發流程", "# 計畫\n\n" + "我先寫測試，我再改程式，我會跑完整套。" * 8 + "\n"),
}


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, int(base.rsplit(":", 1)[1])
    httpd.shutdown()


def write_manifest(tmp_path: Path, bodies: dict[str, tuple[str, str]] = BODIES, extra: dict | None = None) -> Path:
    entries = []
    for name, (topic, text) in bodies.items():
        file = tmp_path / "src" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        entries.append({"path": str(file), "label": name, "domain": "Sai", "topic": topic})
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": 1, "entries": entries, **(extra or {})}), encoding="utf-8")
    return manifest


def get(core_port: int, path: str) -> dict:
    import urllib.request

    with urllib.request.urlopen(f"http://127.0.0.1:{core_port}{path}", timeout=20) as resp:
        return json.loads(resp.read())


def sai_topics(port: int) -> dict[str, int]:
    domain = next(d for d in get(port, "/v1/library")["domains"] if d["domain"] == "Sai")
    return {t["topic"]: t["count"] for t in domain["topics"]}


def test_manifest_with_a_missing_file_stops_before_any_request(tmp_path, capsys):
    manifest = write_manifest(tmp_path)
    (tmp_path / "src" / "architecture.md").unlink()
    assert imp.main(["--manifest", str(manifest), "--port", UNUSED_PORT]) == 2
    assert "file not found" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [
    {"version": 2, "entries": []},
    {"version": 1, "entries": [{"path": "a.md", "domain": "Sai"}]},
    {"version": 1, "entries": [{"path": "/x/a.md", "domain": "Sai", "topic": "t"}]},
    {"version": 1, "entries": [{"path": "a.md", "domain": "Sai", "topic": "t"}, {"path": "A.md", "domain": "Sai", "topic": "t"}]},
])
def test_bad_manifest_is_refused(tmp_path, bad):
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps(bad), encoding="utf-8")
    assert imp.main(["--manifest", str(manifest), "--port", UNUSED_PORT]) == 2


def test_a_secret_stops_the_run_and_the_report_has_no_value(tmp_path, capsys):
    key = "sk-" + "a1B2c3D4" * 4
    bodies = {**BODIES, "leaky.md": ("整體架構", f"# 設定\n\nOPENAI key is {key}\n")}
    manifest = write_manifest(tmp_path, bodies)
    assert imp.main(["--manifest", str(manifest), "--port", UNUSED_PORT]) == 2
    err = capsys.readouterr().err
    assert "leaky.md (openai_style_key)" in err and key not in err and "a1B2c3D4" not in err
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2


def test_check_passes_a_clean_manifest_without_a_port(tmp_path, capsys):
    assert imp.main(["--manifest", str(write_manifest(tmp_path)), "--check"]) == 0
    assert f"{len(BODIES)} files scanned, 0 matched" in capsys.readouterr().out


def test_import_shelves_by_owner_and_a_rerun_changes_nothing(server, tmp_path, capsys):
    core, port = server
    manifest = write_manifest(tmp_path, extra={"questions": []})
    argv = ["--manifest", str(manifest), "--port", str(port)]

    assert imp.main(argv) == 0
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1, "開發流程": 1}
    listed = get(port, "/v1/library/sources?domain=Sai")["sources"]
    assert len(listed) == len(BODIES)
    assert {get(port, f"/v1/library/sources/{s['id']}")["source"]["by"] for s in listed} == {"owner"}
    assert all(s["active"] for s in listed)  # the plan-named, first-person file was activated too

    state_files = sorted((core.collections.root / "state").glob("*.json"))
    shelf_rows = core.library.file.read_text(encoding="utf-8")
    capsys.readouterr()

    assert imp.main(argv) == 0
    assert "already imported: 4, to import: 0" in capsys.readouterr().out
    assert sorted((core.collections.root / "state").glob("*.json")) == state_files
    assert core.library.file.read_text(encoding="utf-8") == shelf_rows
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1, "開發流程": 1}


def test_a_changed_file_is_imported_again_and_the_rest_are_not(server, tmp_path, capsys):
    _core, port = server
    manifest = write_manifest(tmp_path)
    argv = ["--manifest", str(manifest), "--port", str(port)]
    assert imp.main(argv) == 0
    (tmp_path / "src" / "pricing.md").write_text("# 定價\n\n訂閱定價改成兩級。\n", encoding="utf-8")
    capsys.readouterr()
    assert imp.main(argv) == 0
    assert "already imported: 3, to import: 1" in capsys.readouterr().out
    assert sai_topics(port)["商業策略"] == 2  # a new version of one document, not a third document


def test_questions_report_whether_the_expected_source_is_in_the_top_five(server, tmp_path, capsys):
    _core, port = server
    manifest = write_manifest(tmp_path, extra={"questions": [
        {"q": "護城河 MOATTOKEN4410", "expect": str(tmp_path / "src" / "strategy.md")}]})
    assert imp.main(["--manifest", str(manifest), "--port", str(port)]) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("| 護城河"))
    assert row.split(" | ")[2] == "yes"
