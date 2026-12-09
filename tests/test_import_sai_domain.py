"""The Sai domain import script: manifest checks, the secret stop, and a rerun that adds nothing.

The runtime is a real loopback server on temp stores. Files are fixtures; the real home directory is never read.
"""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.quick

_SPEC = importlib.util.spec_from_file_location(
    "import_sai_domain", Path(__file__).resolve().parent.parent / "scripts" / "import_sai_domain.py")
imp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(imp)

UNUSED_PORT = "1"
BODIES = {
    "strategy.md": ("商業策略", "# 策略\n\n長期護城河來自使用者自己的資料。護城河 MOATTOKEN4410。\n"),
    "pricing.md": ("商業策略", "# 定價\n\n訂閱定價分三級。\n"),
    "architecture.md": ("整體架構", "# 架構\n\n資料各自存放在自己的邊界內。\n"),
}
PERSONAL_FILE = {"home/plan.md": ("開發流程", "# 計畫\n\n" + "我先寫測試，我再改程式，我會跑完整套。" * 8 + "\n")}


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    _region(core, "Sai")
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


def _region(core, label: str) -> str:
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    return core.domain_candidates.form_or_reinforce(workspace_id=core.workspace_id, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id


def get(core_port: int, path: str) -> dict:
    import urllib.request

    with urllib.request.urlopen(f"http://127.0.0.1:{core_port}{path}", timeout=20) as resp:
        return json.loads(resp.read())


def sai_topics(port: int) -> dict[str, int]:
    region = next(g["region_id"] for g in get(port, "/v1/library")["groups"] if g["name"] == "Sai")
    counts: dict[str, int] = {}
    for source in get(port, f"/v1/library/sources?region_id={region}")["sources"]:
        counts[source["source_folder"]] = counts.get(source["source_folder"], 0) + 1
    return counts


def sai_sources(port: int) -> list[dict]:
    region = next(g["region_id"] for g in get(port, "/v1/library")["groups"] if g["name"] == "Sai")
    return get(port, f"/v1/library/sources?region_id={region}")["sources"]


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
    assert "leaky.md (runtime_key_shape_1)" in err and key not in err and "a1B2c3D4" not in err
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2


LEAKS = {
    "short password": "password: Sai2026" + "x!",
    "upper short password": "PASSWORD=abcd1234" + "efgh",
    "zh password": "密碼：Sai2026" + "x!",
    "zh key": "金鑰: abcd1234" + "efgh",
    "full width colon": "api_key：abcd1234" + "efgh5678",
    "backticked": "token = `abcd1234" + "efgh5678`",
    "quoted json": '{"secret": "abcd1234' + 'efgh5678"}',
    "google api key": "AIza" + "Sy" + "A" * 33,
    "google refresh": "1//" + "0g" + "B" * 30,
    "nvidia": "nvapi-" + "C" * 30,
    "cerebras": "csk-" + "d" * 30,
    "notion": "ntn_" + "E" * 30,
    "notion legacy": "secret_" + "F" * 30,
    "slack": "xoxb-" + "1234567890-" + "abcdef",
    "bearer": "Authorization: Bearer " + "g" * 30,
    "jwt": "eyJ" + "hbGciOiJIUzI1" + ".eyJzdWIiOiIxMjM0" + ".SflKxwRJSMeKKF2QT4",
}


@pytest.mark.parametrize("text", LEAKS.values(), ids=LEAKS.keys())
def test_every_credential_format_stops_the_run_with_the_rule_name_only(tmp_path, capsys, text):
    manifest = write_manifest(tmp_path, {**BODIES, "leaky.md": ("整體架構", f"# 設定\n\n{text}\n")})
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2
    err = capsys.readouterr().err
    assert "leaky.md (" in err and text.split()[-1].strip("`\"}") not in err


GLUED_KEYS = {
    "openai": "sk-" + "a1B2c3D4" * 4,
    "groq": "gsk_" + "a1B2c3D4" * 6,
    "tavily": "tvly-dev-" + "a1B2c3D4" * 4,
    "google access": "ya29.a0" + "Ab1_-Cd2" * 5,
    "aws": "AKIA" + "Q" * 16,
    "github": "ghp_" + "a1B2c3D4" * 5,
    **{name: LEAKS[name] for name in
       ["google api key", "google refresh", "nvidia", "cerebras", "notion", "notion legacy", "slack", "jwt"]},
    "bearer": "Bearer " + "a1B2c3D4" * 4,
    "bearer with a dot": "Bearer ab." + "9f8a7b6c" * 3,
    "bearer base64": "Bearer abCd+" + "a1B2c3D4" * 4 + "=",
}


@pytest.mark.parametrize("key", GLUED_KEYS.values(), ids=GLUED_KEYS.keys())
def test_a_key_right_after_a_chinese_character_or_an_underscore_stops_the_run(tmp_path, key):
    body = write_manifest(tmp_path, {**BODIES, "leaky.md": ("整體架構", "")}).parent / "src" / "leaky.md"
    for text in [f"金鑰{key}", f"my_{key}", f"金鑰{key}是舊的"]:
        body.write_text(text, encoding="utf-8")
        assert imp.main(["--manifest", str(tmp_path / "manifest.json"), "--check"]) == 2, text


@pytest.mark.parametrize("text", [
    "風險risk-assessment-2026.pdf", "my_task-management-20261209103000.md", "client_secret_rotation_policy_v2",
    "使用secret_manager_configuration設定", "pages = n_1//batch_size", "call _gsk_renderer_new here",
    "使用Bearer authentication-scheme 登入", "任務task-a1b2c3d4e5f6",
])
def test_ordinary_text_after_a_chinese_character_or_an_underscore_passes(tmp_path, text):
    manifest = write_manifest(tmp_path, {**BODIES, "plain.md": ("整體架構", text)})
    assert imp.main(["--manifest", str(manifest), "--check"]) == 0


@pytest.mark.parametrize("text", [
    "token_api-key=abcd1234efgh", "my_secret_token_old: abcd1234efgh", "密碼token=abcd1234efgh", "tokentoken2 = abcd1234efgh",
])
def test_a_value_after_several_key_words_stops_the_run(tmp_path, text):
    manifest = write_manifest(tmp_path, {**BODIES, "leaky.md": ("整體架構", text)})
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2


@pytest.mark.parametrize("word", ["secret_", "token", "密碼", "api-key_", "passwd"])
def test_a_long_run_of_key_words_does_not_stall_the_scan(word):
    for size in (60_000, 480_000):  # a quadratic scan fails at the first size, in seconds
        started = time.perf_counter()
        assert not imp.SECRET_RULES["credential_assignment"].search(word * (size // len(word)))
        assert time.perf_counter() - started < 2


JWT = "eyJ" + "hbGciOiJIUzI1" + ".eyJzdWIiOiIxMjM0" + ".SflKxwRJSMeKKF2QT4"


@pytest.mark.parametrize(
    "text",
    [
        JWT,
        f"token={JWT}",
        f"https://x.test/cb?access_token={JWT}&state=1",
        f"Authorization: Bearer {JWT}",
        f"金鑰{JWT}是舊的",
        f"my_{JWT}",
        f"x-{JWT}",
        f"-eyJabcdefgh-eyJabcdefgh{JWT[3:]}",
        f"xeyJabcdefgh-{JWT}",
        "eyJ" + "a_b-c" * 3 + "." + "x-y_z" * 3 + "." + "s_t-u" * 3,
    ],
)
def test_the_jwt_rule_finds_every_token_it_found_before(text):
    assert imp.SECRET_RULES["jwt"].search(text)


@pytest.mark.parametrize(
    "text",
    [
        "xeyJabcdefgh.aaaaaaaa.bbbbbbbb",
        "eyJabc.aaaaaaaa.bbbbbbbb",
        "eyJabcdefgh.aaa.bbbbbbbb",
        "eyJabcdefgh.aaaaaaaa.bb",
        "eyJabcdefgh aaaaaaaa.bbbbbbbb.cccccccc",
    ],
)
def test_the_jwt_rule_passes_text_it_passed_before(text):
    assert not imp.SECRET_RULES["jwt"].search(text)


@pytest.mark.parametrize("unit", ["-eyJabcdefgh", "eyJabcdefgh", "_eyJ", "金鑰eyJabc"])
def test_a_long_run_of_token_starts_does_not_stall_the_jwt_rule(unit):
    for size in (60_000, 480_000):  # a quadratic scan fails at the first size, in seconds
        started = time.perf_counter()
        assert not imp.SECRET_RULES["jwt"].search(unit * (size // len(unit)))
        assert time.perf_counter() - started < 2


def test_a_utf16_file_is_decoded_before_the_scan_and_binary_is_refused(tmp_path, capsys):
    manifest = write_manifest(tmp_path)
    leaky = tmp_path / "src" / "strategy.md"
    leaky.write_bytes(("# x\n\npassword: Sai2026" + "x!\n").encode("utf-16"))
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2
    assert "strategy.md (credential_assignment)" in capsys.readouterr().err
    leaky.write_bytes(b"\x00\x01\x02 not text")
    assert imp.main(["--manifest", str(manifest), "--check"]) == 2
    assert "cannot scan" in capsys.readouterr().err
    leaky.write_bytes("# 策略\n\n乾淨的內容。\n".encode("utf-16"))
    assert imp.main(["--manifest", str(manifest), "--check"]) == 0


def test_check_passes_a_clean_manifest_without_a_port(tmp_path, capsys):
    assert imp.main(["--manifest", str(write_manifest(tmp_path)), "--check"]) == 0
    assert f"{len(BODIES)} files scanned, 0 matched" in capsys.readouterr().out


def test_import_moves_into_the_region_by_owner_and_a_rerun_changes_nothing(server, tmp_path, capsys):
    core, port = server
    manifest = write_manifest(tmp_path, extra={"questions": []})
    argv = ["--manifest", str(manifest), "--port", str(port)]

    assert imp.main(argv) == 0
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1}
    listed = sai_sources(port)
    assert len(listed) == len(BODIES)
    owner_moves = [p for p in core.domain_placements.list_all(workspace_id=core.workspace_id)
                   if any(r.startswith("manual:") for r in p.observation_refs)]
    assert sorted(p.knowledge_ref for p in owner_moves) == sorted(s["id"] for s in listed)
    assert all(s["active"] for s in listed)

    state_files = sorted((core.collections.root / "state").glob("*.json"))
    shelf_rows = core.library.file.read_text(encoding="utf-8")
    placement_rows = core.domain_placements.file_path().read_text(encoding="utf-8") if core.domain_placements.is_persistent else None
    capsys.readouterr()

    assert imp.main(argv) == 0
    assert "already imported: 3, to import: 0" in capsys.readouterr().out
    assert sorted((core.collections.root / "state").glob("*.json")) == state_files
    assert core.library.file.read_text(encoding="utf-8") == shelf_rows
    if placement_rows is not None:
        assert core.domain_placements.file_path().read_text(encoding="utf-8") == placement_rows
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1}


def test_a_changed_file_is_imported_again_and_the_rest_are_not(server, tmp_path, capsys):
    _core, port = server
    manifest = write_manifest(tmp_path)
    argv = ["--manifest", str(manifest), "--port", str(port)]
    assert imp.main(argv) == 0
    (tmp_path / "src" / "pricing.md").write_text("# 定價\n\n訂閱定價改成兩級。\n", encoding="utf-8")
    capsys.readouterr()
    assert imp.main(argv) == 0
    assert "already imported: 2, to import: 1" in capsys.readouterr().out
    assert sai_topics(port)["商業策略"] == 2


def test_questions_report_whether_the_expected_source_is_in_the_top_five(server, tmp_path, capsys):
    _core, port = server
    manifest = write_manifest(tmp_path, extra={"questions": [
        {"q": "護城河 MOATTOKEN4410", "expect": str(tmp_path / "src" / "strategy.md")}]})
    assert imp.main(["--manifest", str(manifest), "--port", str(port)]) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("| 護城河"))
    assert row.split(" | ")[2] == "yes"


def test_a_personal_file_stays_on_its_card_and_the_others_are_placed_once(server, tmp_path, capsys):
    _core, port = server
    manifest = write_manifest(tmp_path, {**BODIES, **PERSONAL_FILE})
    argv = ["--manifest", str(manifest), "--port", str(port)]

    assert imp.main(argv) == 1
    err = capsys.readouterr().err
    assert "home/plan.md (Personal signals: " in err and "first_person" in err
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1}
    assert len(sai_sources(port)) == len(BODIES)

    assert imp.main(argv) == 1
    assert "already imported: 3, to import: 1" in capsys.readouterr().out
    assert sai_topics(port) == {"商業策略": 2, "整體架構": 1}
    assert len(sai_sources(port)) == len(BODIES)
