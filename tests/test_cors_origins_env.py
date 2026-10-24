"""SaaS readiness (F.3 #13): CORS page origins are configuration.
SAI_ALLOWED_ORIGINS adds origins; the defaults and the Host check stay."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from sai.runtime import server

DEFAULTS = {"http://localhost:5173", "http://127.0.0.1:5173"}


def test_extra_origins_keeps_only_bare_http_origins():
    raw = " https://app.example.com/, HTTP://Localhost:3000 ,junk, http://u@h:1, https://x.io/path, , ftp://a"
    assert server._extra_origins(raw) == {"https://app.example.com", "http://localhost:3000"}
    assert server._extra_origins("") == frozenset()


def test_defaults_unchanged_without_the_variable():
    assert DEFAULTS <= server._ALLOWED_ORIGINS


def test_variable_adds_origins_at_import():
    env = {**os.environ, "SAI_ALLOWED_ORIGINS": "https://app.example.com,http://localhost:3000"}
    out = subprocess.run(
        [sys.executable, "-c", "from sai.runtime import server; import json; print(json.dumps(sorted(server._ALLOWED_ORIGINS)))"],
        env=env, capture_output=True, text=True, check=True, timeout=120,
    )
    assert set(json.loads(out.stdout.strip().splitlines()[-1])) == DEFAULTS | {"https://app.example.com", "http://localhost:3000"}
