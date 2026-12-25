"""A failure that may have been served stops the model chain, whatever words it comes in.

`codex_cli_server_errors.json` holds real output: the installed Codex CLI, pointed at a server on 127.0.0.1 that
answered with these statuses. The messages in this file are of the forms the CLI's own binary holds, not captured ones.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.models.errors import stream_error_response
from sai.models.provider_chain import CHAIN_SWITCH
from sai.models.providers.codex_cli import CodexCliProvider, _classify

CAPTURED = json.loads(
    (Path(__file__).parent / "fixtures" / "codex_cli_server_errors.json").read_text(encoding="utf-8")
)["cases"]
REFUSED = {"429-usage-limit": "QUOTA_EXHAUSTED", "429-rate-limit": "RATE_LIMITED"}


@pytest.mark.parametrize("case", CAPTURED)
def test_what_the_codex_cli_prints_for_a_server_error_stops_the_chain(case: str) -> None:
    got = CodexCliProvider().parse("\n".join(CAPTURED[case]["stdout"]), "", CAPTURED[case]["exit"], "m", 0.0)
    assert got.error_code == REFUSED.get(case, "PROVIDER_ERROR")
    assert (got.error_code in CHAIN_SWITCH) == (case in REFUSED)


@pytest.mark.parametrize(
    "message, code",
    [
        ("503 Service Unavailable: rate limit service is down", "PROVIDER_ERROR"),
        ("HTTP/1.1 502 Bad Gateway, usage limit check failed", "PROVIDER_ERROR"),
        ("request failed: status_code=500, too many requests upstream", "PROVIDER_ERROR"),
        ('{"statusCode":504,"message":"usage limit lookup timed out"}', "PROVIDER_ERROR"),
        ("stream disconnected before completion: rate limit check failed", "PROVIDER_ERROR"),
        ("stream disconnected before completion: unexpected status 429 Too Many Requests", "RATE_LIMITED"),
        ("rate limit exceeded: last status: 429 Too Many Requests", "RATE_LIMITED"),
        ("You've hit your usage limit after 503 requests", "QUOTA_EXHAUSTED"),
        ("rate limit reached", "RATE_LIMITED"),
    ],
)
def test_a_codex_message_that_states_a_server_error_is_not_a_refusal(message: str, code: str) -> None:
    assert _classify(message).value == code


@pytest.mark.parametrize("field", ["status_code", "status", "code"])
def test_a_status_in_a_stream_error_counts_as_text_too(field: str) -> None:
    def read(value: object) -> tuple[str | None, object]:
        event = {"error": {field: value, "message": "rate limit service"}}
        got = stream_error_response(event, provider="qwen", model="m", latency_ms=1.0)
        return got.error_code, (got.metadata or {}).get("http_status")

    assert read("503") == read(503) and read("503")[0] == "PROVIDER_ERROR"
    assert read("429") == read(429) and read("429")[0] == "RATE_LIMITED"
    assert read("5030") == read(None)
