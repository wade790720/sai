import time

import pytest

from sai.models.secrets import redact

pytestmark = pytest.mark.quick

KEYS = [
    "sk-" + "a1B2c3D4" * 4,
    "sk-" + "0f3a9c7e" * 4,
    "sk-ant-api03-" + "Ab1_-Cd2" * 5,
    "sk-proj-" + "Ab1_-Cd2" * 5,
    "sk-svcacct-" + "Ab1_-Cd2" * 5,
    "sk-or-v1-" + "0f3a9c7e" * 8,
    "gsk_" + "a1B2c3D4" * 6,
    "tvly-dev-" + "a1B2c3D4" * 4,
    "ya29.a0" + "Ab1_-Cd2" * 5,
    "1//0g" + "Ab1_-Cd2" * 5,
]
BEFORE = ["", "look up ", "\n", '"', "'", "key=", "key:", "https://host/", "key_", "key-", "金鑰", "金鑰：",
          "c", "key", "9", "\\n", "%3D", "%20", "\x1b[0m"]


ORDINARY = [
    "risk-assessment.pdf", "task-management", "disk-encryption", "Risk-Assessment_Final-v2.pdf",
    "task-20261208-review.md", "disk-encryption-2024-Q1", "risk-assessment2024.pdf", "風險 risk-assessment 報告",
    "https://example.com/flask-application-structure/", "ask-the-librarian", "risk-task-management",
]


def test_ordinary_words_stay():
    assert [redact(text) for text in ORDINARY] == ORDINARY


def test_keys_are_redacted_after_any_text():
    for before in BEFORE:
        for key in KEYS:
            assert redact(f"{before}{key} end") == f"{before}[REDACTED] end"


def test_a_key_made_of_words_is_redacted_where_a_key_can_start():
    for before in ["", " ", '"', "=", ":", "/", "_", "金鑰", "\\n", "%3D"]:
        assert redact(before + "sk-my-master-key") == before + "[REDACTED]"


def test_a_key_inside_a_run_of_words_is_redacted():
    key = "a1B2c3D4" * 4
    assert key not in redact(f"risk-assessment-sk-{key}")
    assert "master" not in redact("risk-assessment-sk-my-master-key")


def test_a_long_run_of_words_does_not_stall():
    started = time.perf_counter()
    redact("ask-" * 50_000)
    redact("ask-the " * 50_000)
    assert time.perf_counter() - started < 5
