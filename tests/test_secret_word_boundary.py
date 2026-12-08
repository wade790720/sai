import json
import time

import httpx
import pytest

from sai.models.errors import _native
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
    "nvapi-" + "Ab1_-Cd2" * 8,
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
    "desk-photo-20261209103000.png", "task-management-1796750000000.md", "task-261209-notes.md",
    "my_disk-20261209103000", "Risk-1234567.pdf", "helpdesk-ticket-123456789",
    "http://host/v1//completions", "x = 1//denominator", "gsk_renderer_new", "gsk_render_node_unref(node)",
    "Papaya29.harvest.csv", "See Himalaya29.summit.jpg.",
]


def test_ordinary_words_stay():
    assert [redact(text) for text in ORDINARY] == ORDINARY


def test_keys_are_redacted_after_any_text():
    for before in BEFORE:
        for key in KEYS:
            assert redact(f"{before}{key} end") == f"{before}[REDACTED] end"


def test_a_key_made_of_words_is_redacted_where_a_key_can_start():
    for before in ["", " ", '"', "=", ":", "/", "_", "金鑰", "\\n", "\\x0a", "%3D", json.dumps("：")[1:-1]]:
        assert redact(before + "sk-my-master-key") == before + "[REDACTED]"


def test_a_cut_cerebras_key_is_redacted():
    for cut in ["abcd1234", "abcdefgh", "12345678", "abcdefgh...wxyz", "ABCD-1234-EFGH-5678"]:
        assert cut[:8] not in redact("csk-" + cut)


def test_the_digits_of_a_cut_key_are_redacted():
    for before in ["", " ", "=", "c", "key", "value", "data", "&lt", "=0A", "\\x0", "3"]:
        for cut in ["123456789", "12345678901234", "or-v1-1234567890", "kimi-1234567890", "svcacct-12345_1234567890"]:
            assert redact(f"{before}sk-{cut}") == f"{before}[REDACTED]"


@pytest.mark.parametrize("cut", [
    "gsk_abcdefgh", "gsk_abcdefgh_new", "gsk_renderer", "gsk_rendererabc", "1//0gabcdef", "1//abcdefgh",
    "1//completionsabc", "ya29.abcdefgh", "ya29.a0abcdef", "ya29.c.abcdefgh", "ya29.d.abcdefgh",
])
def test_a_cut_groq_or_google_key_is_redacted_after_any_text(cut):
    for before in [*BEFORE, "Papa", "/v"]:
        assert redact(f"{before}{cut} end") == f"{before}[REDACTED] end"


@pytest.mark.parametrize("wrap", [str, lambda m: json.dumps({"error": m}),
                                  lambda m: json.dumps({"error": {"message": m}})])
def test_a_provider_error_is_redacted_before_it_is_cut(wrap):
    text = wrap("x" * 270 + " sk-a1B2" + "a1B2c3D4" * 4)
    for cut in range(0, 40):
        message = _native(httpx.Response(401, text=text.replace("x" * 270, "x" * (270 + cut))))[1]
        assert "a1B2" not in message


def test_a_key_inside_a_run_of_words_is_redacted():
    key = "a1B2c3D4" * 4
    assert key not in redact(f"risk-assessment-sk-{key}")
    assert "master" not in redact("risk-assessment-sk-my-master-key")


def test_a_long_run_of_words_does_not_stall():
    started = time.perf_counter()
    redact("ask-" * 50_000)
    redact("ask-the " * 50_000)
    redact("gsk_renderer_" * 50_000)
    redact("ya29." + "ya29.ab" * 50_000)
    redact(("task-12345678" + "-12345678" * 30 + "-x1x ") * 1_000)
    assert time.perf_counter() - started < 5
