"""POST /v1/reranks of sai/retrieval_server.py gives probabilities. The app is the real one. The model, torch and the web
framework are MOCK, because none of them is installed in Sai's own Python."""

from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from sai import retrieval_server

pytestmark = pytest.mark.quick

#: What the MOCK model reads from each passage. 0.4 and 0.94 are logits that look like probabilities.
LOGITS = {"weak": 0.4, "middle": 0.94, "strong": math.log(9), "none": -7.0, "sure": 5.0}


def _identity(logit: float) -> float:
    return logit


def _sigmoid(logit: float) -> float:
    return 1 / (1 + math.exp(-logit))


class _Reranker:
    """MOCK CrossEncoder: predict applies the activation it is given, else the one that the model's files name."""

    def __init__(self, own_activation: Callable[[float], float]) -> None:
        self.own_activation = own_activation

    def predict(
        self, pairs: list[list[str]], batch_size: int, activation_fn: Callable[[float], float] | None = None
    ) -> list[float]:
        return [(activation_fn or self.own_activation)(LOGITS[passage]) for _query, passage in pairs]


@pytest.fixture
def routes(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The handlers that main() registers, by path."""
    found: dict[str, Any] = {}

    class App:
        def get(self, path: str) -> Callable[[Any], Any]:
            return lambda handler: found.setdefault(path, handler)

        post = get

    server = SimpleNamespace(run=lambda sockets: sockets[0].close())
    for name, module in {
        "torch.nn": SimpleNamespace(Sigmoid=lambda: _sigmoid),
        "fastapi": SimpleNamespace(FastAPI=App, HTTPException=RuntimeError),
        "pydantic": SimpleNamespace(BaseModel=SimpleNamespace),
        "uvicorn": SimpleNamespace(Config=lambda *_a, **_k: None, Server=lambda _config: server),
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return found


@pytest.mark.parametrize("own_activation", [_identity, _sigmoid], ids=["Qwen3-Reranker", "bge-reranker-v2-m3"])
def test_every_score_is_the_probability_of_the_logit(
    monkeypatch: pytest.MonkeyPatch, routes: dict[str, Any], own_activation: Callable[[float], float]
) -> None:
    loaded = {"reranker": _Reranker(own_activation), "device": "cpu", "dim": 1024}
    monkeypatch.setattr(retrieval_server, "load_models", lambda *_a: loaded)
    monkeypatch.setattr(sys, "argv", ["server", "--port", "0", "--embed-model", "e", "--rerank-model", "r"])
    retrieval_server.main()
    deadline = time.monotonic() + 20
    while routes["/health"]()["state"] != "ready" and time.monotonic() < deadline:
        time.sleep(0.01)

    passages = list(LOGITS)
    found = routes["/v1/reranks"](SimpleNamespace(query="q", documents=passages, top_n=None))["results"]
    scores = [(passages[r["index"]], round(r["relevance_score"], 2)) for r in found]
    assert scores == [("sure", 0.99), ("strong", 0.9), ("middle", 0.72), ("weak", 0.6), ("none", 0.0)]
