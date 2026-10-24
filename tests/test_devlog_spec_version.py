"""devlog.py takes spec_version from SPEC.yaml and fails closed (DOCS-DEVLOG-SPEC-VERSION-001)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import devlog  # noqa: E402


@pytest.fixture
def spec(tmp_path):
    p = tmp_path / "SPEC.yaml"
    p.write_text('system:\n  version: "9.9"\n', encoding="utf-8")
    return p


def _norm(spec_path, **raw):
    return devlog.normalize_entry({"task": "T", **raw}, spec_path=spec_path)


def test_default_comes_from_spec(spec):
    assert _norm(spec)["spec_version"] == "9.9"


def test_matching_explicit_version_ok(spec):
    assert _norm(spec, spec_version="9.9")["spec_version"] == "9.9"


def test_unreadable_spec_fails_closed(tmp_path):
    with pytest.raises(SystemExit, match="Cannot read canonical spec version"):
        _norm(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("system: {}\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Cannot read canonical spec version"):
        _norm(bad)


def test_mismatch_rejected(spec):
    with pytest.raises(SystemExit, match="does not match canonical SPEC 9.9"):
        _norm(spec, spec_version="0.1")


def test_override_allows_mismatch(spec):
    e = devlog.normalize_entry({"task": "T", "spec_version": "0.1"}, spec_path=spec, allow_spec_override=True)
    assert e["spec_version"] == "0.1"


def test_real_spec_is_readable():
    assert devlog.canonical_spec_version()
