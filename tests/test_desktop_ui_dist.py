from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.quick


@pytest.mark.parametrize("override", [False, True])
def test_runtime_ui_dist_environment_precedence(tmp_path, override):
    env = dict(os.environ)
    env.pop("SAI_UI_DIST", None)
    packaged_ui = tmp_path / "packaged-ui"
    if override:
        env["SAI_UI_DIST"] = str(packaged_ui)
    result = subprocess.run(
        [sys.executable, "-c", "from sai.runtime.server import UI_DIST; print(UI_DIST)"],
        env=env, capture_output=True, text=True, check=True, timeout=30,
    )
    expected = packaged_ui if override else Path(__file__).resolve().parents[1] / "ui" / "dist"
    assert Path(result.stdout.strip()) == expected
