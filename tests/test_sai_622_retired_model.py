"""A retired model (HTTP 410, "end of life") is INVALID_MODEL, so the walk moves on to the next model.

The body is the one NVIDIA returned on 2026-12-17 for meta/llama-3.3-70b-instruct. No network.
"""

from __future__ import annotations

import time

import httpx
import pytest

from sai.models.errors import classify, http_error_response
from sai.models.provider_chain import walk
from sai.models.providers.codex_cli import CodexCliProvider
from sai.models.providers.codex_cli import _classify as codex_classify
from sai.models.schema import ModelRequest, ModelResponse
from sai.models.schema import ProviderErrorCode as E
from sai.models.secrets import redact
from tests.test_sai_620d_providers import Stub, _router

pytestmark = pytest.mark.quick

GONE = (
    '{"type":"about:blank","title":"Gone","status":410,"detail":"The model \'meta/llama-3.3-70b-instruct\' '
    'has reached its end of life on 2026-08-26T09:00:00Z and is no longer available."}'
)


def test_the_nvidia_410_body_is_invalid_model() -> None:
    assert classify(410, "about:blank", GONE) == E.INVALID_MODEL


@pytest.mark.parametrize(
    "message",
    [
        "This model has been retired",
        "The model gpt-x was decommissioned",
        "model x is no longer supported",
        "model is no longer available",
        "Model reached end-of-life",
    ],
)
def test_retired_model_wordings_are_invalid_model_at_any_status(message: str) -> None:
    assert classify(500, "", message) == E.INVALID_MODEL


@pytest.mark.parametrize(
    "message",
    [
        "Service no longer available, try again later",
        "This endpoint is deprecated",
        "The modeling service is down",
    ],
)
def test_retirement_words_without_a_model_are_not_invalid_model(message: str) -> None:
    assert classify(500, "", message) == E.PROVIDER_ERROR


def test_a_410_alone_is_invalid_model() -> None:
    assert classify(410, "", "Gone") == E.INVALID_MODEL


def test_a_403_naming_a_retired_model_moves_to_the_next_model_without_marking_the_key() -> None:
    assert classify(403, "", "Model x is no longer available on your current plan") == E.INVALID_MODEL


@pytest.mark.parametrize(
    "stderr",
    [
        "warning: model_reasoning_summary is deprecated, use model_reasoning_effort\nerror: stream disconnected",
        "Error: config key model_provider is deprecated",
    ],
)
def test_a_deprecated_model_setting_in_codex_stderr_is_not_a_retired_model(stderr: str) -> None:
    assert codex_classify(stderr) == E.PROVIDER_ERROR


@pytest.mark.parametrize("status", [400, 500])
def test_a_deprecated_model_is_still_served(status: int) -> None:
    assert classify(status, "", "The model gpt-x is deprecated") != E.INVALID_MODEL


@pytest.mark.parametrize(
    "stderr",
    [
        "warning: the model gpt-5-codex is deprecated and will be removed\nerror: stream disconnected",
        "2026-12-17T10:00:00Z WARN codex_core: model gpt-5-codex reaches end of life\nerror: stream disconnected",
    ],
)
def test_a_codex_warning_about_the_model_does_not_decide_a_network_failure(stderr: str) -> None:
    assert codex_classify(stderr) == E.PROVIDER_ERROR


def test_a_codex_error_line_naming_a_retired_model_is_invalid_model() -> None:
    assert codex_classify("error: The model gpt-x is no longer available") == E.INVALID_MODEL


@pytest.mark.parametrize(
    "message",
    [
        "The model is loading! This region is no longer available.",
        '{"detail":"The model is loading.","note":"this region is no longer available"}',
        "model is overloaded; this region is no longer available",
    ],
)
def test_a_retirement_after_a_sentence_end_is_not_about_the_model(message: str) -> None:
    assert classify(503, "", message) == E.PROVIDER_ERROR


def test_a_deprecation_in_the_next_sentence_is_not_about_the_model() -> None:
    assert classify(503, "", "The model is loading. Note: the v1beta endpoint is deprecated.") == E.PROVIDER_ERROR


def test_a_deprecated_parameter_is_a_bad_request() -> None:
    assert classify(400, "", "This model does not support the deprecated functions parameter") == E.INVALID_REQUEST


def _answer(model: str) -> ModelResponse:
    if model == "retired":
        r = httpx.Response(410, text=GONE, request=httpx.Request("POST", "https://fake.invalid/v1"))
        return http_error_response(r, provider="nvidia", model=model, latency_ms=1.0)
    return ModelResponse(text="ok", provider="nvidia", model=model, usage={"total_tokens": 2})


def test_a_410_on_the_first_model_moves_the_walk_to_the_next_model() -> None:
    r = _router(nvidia=Stub("nvidia", "retired", respond=_answer))
    res, attempts, stop = walk(
        r, ModelRequest(prompt="hi"), provider="nvidia", models=["retired", "current"], task_type="essence"
    )
    assert stop is None
    assert [a["model"] for a in attempts] == ["retired", "current"]
    assert attempts[0]["error_code"] == E.INVALID_MODEL.value
    assert res.status == "ok" and res.model == "current"


@pytest.mark.parametrize(
    ("stderr", "code"),
    [
        ("Warning: You've hit your usage limit. Try again later.", E.QUOTA_EXHAUSTED),
        ("2026-12-17T10:00:00Z WARN codex_core::client: usage limit reached", E.QUOTA_EXHAUSTED),
        ("ERROR codex_core: You've hit your usage limit (warn: see https://chatgpt.com/usage)", E.QUOTA_EXHAUSTED),
        ("[warn] usage limit", E.QUOTA_EXHAUSTED),
        ("WARN codex_core: unexpected status 401 Unauthorized", E.AUTH_FAILED),
        ("warning: not logged in. Run codex login", E.AUTH_FAILED),
        ("WARN codex_core: unexpected status 401\nERROR codex_exec: exceeded retry limit", E.AUTH_FAILED),
        ("WARN codex_core: unexpected status 429 Too Many Requests\nerror: stream disconnected", E.RATE_LIMITED),
        (
            "WARN codex_core: You exceeded your current quota; retrying 1/5\nERROR: exceeded retry limit",
            E.QUOTA_EXHAUSTED,
        ),
        ("WARN codex_core: insufficient_quota\nERROR: exceeded retry limit", E.QUOTA_EXHAUSTED),
        ("warning: Invalid API key provided\nerror: stream disconnected", E.AUTH_FAILED),
        ("WARN codex_core: billing hard limit reached\nERROR: exceeded retry limit", E.BILLING_REQUIRED),
        ("WARN codex_core: credit balance is too low\nerror: giving up", E.BILLING_REQUIRED),
        ("WARN codex_core: The model gpt-x does not exist\nERROR: exceeded retry limit", E.INVALID_MODEL),
    ],
)
def test_a_codex_warning_line_still_reports_quota_sign_in_rate_limit_and_billing(stderr: str, code: E) -> None:
    assert codex_classify(stderr) == code


def test_a_codex_warning_cut_by_the_stderr_tail_does_not_decide_the_failure() -> None:
    stderr = (
        "2026-12-17T10:00:00Z WARN codex_core: the configured model gpt-5-codex reaches end of life on 2027-01-01\n"
        "ERROR codex_exec: stream disconnected before completion: " + "x" * 270 + " sk-abcdefghijklmnop\n"
    )
    r = CodexCliProvider().parse("", stderr, 1, "gpt-5-codex", time.perf_counter())
    assert r.error_code == E.PROVIDER_ERROR.value
    assert r.error == redact(stderr.strip()[-400:])
    assert "sk-abcdefghijklmnop" not in r.error


def test_a_hyphenated_model_word_is_not_the_word_model() -> None:
    assert classify(500, "", "multi-model router is no longer supported") == E.PROVIDER_ERROR
