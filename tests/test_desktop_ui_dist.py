from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from sai.runtime import server

pytestmark = pytest.mark.quick


@pytest.mark.parametrize("override", [False, True])
def test_runtime_ui_dist_environment_precedence(tmp_path, monkeypatch, override):
    """Runs server.py's body again in this process, where its imports are loaded: a cold import of the runtime
    took over 30 s under parallel test load."""
    monkeypatch.delenv("SAI_UI_DIST", raising=False)
    packaged_ui = tmp_path / "packaged-ui"
    if override:
        monkeypatch.setenv("SAI_UI_DIST", str(packaged_ui))
    spec = importlib.util.spec_from_file_location("sai.runtime._ui_dist_probe", server.__file__)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    expected = packaged_ui if override else Path(__file__).resolve().parents[1] / "ui" / "dist"
    assert probe.UI_DIST == expected
