"""SAI-680, ADR-134 point 6: a retrieval grant for Sai's server on this computer asks only before a download."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from sai.knowledge import library_jobs
from sai.runtime import retrieval_service
from tests.test_living_004r1 import WS
from tests.test_retrieval_hybrid_001 import MockEmbedding, _core, _grant


class LocalEmbedding(MockEmbedding):
    name, host = "local_retrieval", "127.0.0.1"


class LocalService:
    """The retrieval service of an engine on this computer, with the weights on disk or not."""

    def __init__(self, engine, weights: bool = True) -> None:
        self.engine, self.weights, self.download = engine, weights, "pins"

    def has_weights(self) -> bool:
        return self.weights

    def setup(self) -> dict:
        return {"state": "ready"}


def _local(tmp_path: Path, *, weights: bool = True):
    core = _core(tmp_path, LocalEmbedding())
    retriever = core.assembler.hybrid_retriever
    assert retriever is not None
    retriever.service = LocalService(retriever.embedder, weights)
    return core, core.library_jobs, retriever


def _rows(jobs) -> list[dict]:
    return [json.loads(line) for line in jobs.grants_file.read_text(encoding="utf-8").splitlines()]


def _at(monkeypatch, when) -> None:
    monkeypatch.setattr(library_jobs, "_now", lambda: when)


def test_a_loopback_grant_renews_once_a_period_and_resets_its_use(tmp_path: Path, monkeypatch) -> None:
    _core_, jobs, _r = _local(tmp_path)
    grant = _grant(_core_, max_tokens=100)
    assert jobs.retrieval_permit(90) is None
    start = library_jobs._now()
    assert jobs.retrieval_preview()["grant"]["expires_at"] == grant["expires_at"]
    _at(monkeypatch, start + timedelta(days=2))
    preview = jobs.retrieval_preview()
    assert preview["problem"] is None and preview["grant"]["id"] == grant["id"]
    renewed = library_jobs.datetime.fromisoformat(preview["grant"]["expires_at"])
    assert renewed == library_jobs.datetime.fromisoformat(grant["expires_at"]) + timedelta(days=30)
    assert preview["grant"]["used_tokens_est"] == 0 and jobs.retrieval_permit(90) is None
    jobs.retrieval_preview()
    assert [r.get("type") for r in _rows(jobs)].count("renewed") == 1


def test_an_expired_loopback_grant_renews_without_asking(tmp_path: Path, monkeypatch) -> None:
    core, jobs, _r = _local(tmp_path)
    grant = _grant(core, ttl_hours=1)
    later = library_jobs._now() + timedelta(days=90)
    _at(monkeypatch, later)
    assert jobs.retrieval_permit(10) is None
    preview = jobs.retrieval_preview()
    assert preview["problem"] is None and preview["grant"]["id"] == grant["id"]
    assert library_jobs.datetime.fromisoformat(preview["grant"]["expires_at"]) == later + timedelta(days=30)


def test_a_revoke_stops_a_renewed_loopback_grant(tmp_path: Path, monkeypatch) -> None:
    core, jobs, _r = _local(tmp_path)
    grant = _grant(core, ttl_hours=1)
    _at(monkeypatch, library_jobs._now() + timedelta(days=3))
    assert jobs.retrieval_permit(0) is None
    jobs.revoke(grant["id"])
    assert jobs.retrieval_permit(0) == "no_grant"
    assert jobs.retrieval_preview()["grant"] is None
    assert jobs.get_grant(grant["id"])["revoked_at"]


def test_an_engine_switch_with_weights_on_disk_reindexes_without_asking(tmp_path: Path) -> None:
    core, jobs, retriever = _local(tmp_path)
    grant = _grant(core)
    retriever.embedder.embedding_model = "Qwen/Other-Embedding"
    assert jobs.retrieval_permit(1) is None
    preview = jobs.retrieval_preview()
    assert preview["problem"] is None
    assert preview["grant"]["id"] == grant["id"] and preview["grant"]["models"][0] == "Qwen/Other-Embedding"
    retriever.build(WS)
    assert retriever.index(WS).model == "Qwen/Other-Embedding"


def test_an_engine_switch_that_needs_new_weights_asks_before_the_download(tmp_path: Path) -> None:
    core, jobs, retriever = _local(tmp_path, weights=False)
    _grant(core)
    retriever.embedder.embedding_model = "Qwen/Other-Embedding"
    assert jobs.retrieval_permit(1) == "weights"
    assert retriever.consented() is False
    assert jobs.retrieval_preview()["problem"] == "weights"
    grant = _grant(core)
    assert grant["models"][0] == "Qwen/Other-Embedding" and jobs.retrieval_permit(1) is None


def test_a_grant_for_another_host_keeps_adr_108(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, MockEmbedding())
    jobs, retriever = core.library_jobs, core.assembler.hybrid_retriever
    assert retriever is not None
    retriever.embedder.host = "retrieval.example.com"
    retriever.service = None
    _grant(core, ttl_hours=1)
    retriever.embedder.embedding_model = "Qwen/Other-Embedding"
    assert jobs.retrieval_permit(1) == "engine_changed"
    retriever.embedder.embedding_model = "mock-embed"
    _at(monkeypatch, library_jobs._now() + timedelta(hours=2))
    preview = jobs.retrieval_preview()
    assert preview["grant"] is None and preview["problem"] == "grant_expired"
    assert not [r for r in _rows(jobs) if r.get("type") == "renewed"]


def test_a_host_change_on_this_computer_still_asks(tmp_path: Path) -> None:
    core, jobs, retriever = _local(tmp_path)
    _grant(core)
    retriever.embedder.host = retriever.service.engine.host = "::1"
    assert jobs.retrieval_permit(1) == "engine_changed"


WHOLE = ["config.json", "modules.json", "tokenizer_config.json", "tokenizer.json", "1_Pooling/config.json"]
SHARDS = {"weight_map": {"a": "model-00001-of-00002.safetensors", "b": "model-00002-of-00002.safetensors"}}


def _snapshot(hub: Path, files: list[str], *, ref: str = "abc") -> Path:
    model = hub / "models--Org--Model"
    snap = model / "snapshots" / "abc"
    (model / "refs").mkdir(parents=True)
    (model / "refs" / "main").write_text(ref, encoding="utf-8")
    for name in files:
        (snap / name).parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(SHARDS) if name.endswith(".index.json") else '{"x": 1}'
        if name == "modules.json":
            normalize = {"idx": 2, "path": "2_Normalize", "type": "sentence_transformers.models.Normalize"}
            body = json.dumps([{"idx": 0, "path": ""}, {"idx": 1, "path": "1_Pooling"}, normalize])
        (snap / name).write_text(body, encoding="utf-8")
    return snap


@pytest.mark.parametrize(
    ("files", "cached"),
    [
        ([*WHOLE, "model.safetensors"], True),
        ([*WHOLE, "model.safetensors.index.json", *SHARDS["weight_map"].values()], True),
        ([*WHOLE, "model.safetensors.index.json", "model-00001-of-00002.safetensors"], False),
        (["config.json", "model.safetensors"], False),
        ([*WHOLE, "training_args.bin"], False),
        ([*WHOLE[:-1], "model.safetensors"], False),
        (["config.json"], False),
        ([], False),
    ],
    ids=[
        "whole",
        "all-shards",
        "shard-missing",
        "no-tokenizer-or-modules",
        "training-args-only",
        "module-folder-missing",
        "config-only",
        "empty",
    ],
)
def test_weights_count_as_on_disk_only_when_an_offline_load_has_every_file(
    tmp_path: Path, monkeypatch, files, cached
) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    _snapshot(tmp_path, files)
    assert retrieval_service.weights_cached("Org/Model") is cached
    assert retrieval_service.weights_cached("Org/Missing") is False


def test_an_empty_or_dangling_weight_file_is_not_on_disk(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = _snapshot(tmp_path, [*WHOLE, "model.safetensors"])
    (snap / "model.safetensors").write_bytes(b"")
    assert retrieval_service.weights_cached("Org/Model") is False
    (snap / "model.safetensors").unlink()
    try:
        (snap / "model.safetensors").symlink_to(tmp_path / "blobs" / "gone")
    except OSError:
        pytest.skip("this account cannot make symlinks")
    assert retrieval_service.weights_cached("Org/Model") is False


def test_only_the_snapshot_main_points_at_counts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    _snapshot(tmp_path, [*WHOLE, "model.safetensors"], ref="other")
    assert retrieval_service.weights_cached("Org/Model") is False


def test_an_expired_grant_whose_engine_needs_new_weights_says_weights(tmp_path: Path, monkeypatch) -> None:
    core, jobs, retriever = _local(tmp_path, weights=False)
    _grant(core, ttl_hours=1)
    retriever.embedder.embedding_model = "Qwen/Other-Embedding"
    _at(monkeypatch, library_jobs._now() + timedelta(days=2))
    assert jobs.retrieval_permit(1) == "weights"
    assert jobs.retrieval_preview()["problem"] == "weights"


def test_weights_deleted_after_the_consent_are_downloaded_only_after_a_new_one(tmp_path: Path) -> None:
    core, jobs, retriever = _local(tmp_path)
    _grant(core)
    assert jobs.retrieval_permit(1) is None
    retriever.service.weights = False
    assert jobs.retrieval_permit(1) == "weights" and retriever.consented() is False
    assert jobs.retrieval_preview()["problem"] == "weights"
    _grant(core)
    assert jobs.retrieval_permit(1) is None and jobs.retrieval_preview()["problem"] is None
    retriever.service.weights = True
    assert jobs.retrieval_permit(1) is None
    retriever.service.weights = False
    assert jobs.retrieval_permit(1) == "weights", "that consent covered one download"


def test_a_grant_stored_before_the_mark_loads_and_gets_it_once(tmp_path: Path) -> None:
    core, jobs, _retriever = _local(tmp_path)
    _grant(core)
    assert not any("weights_seen" in row for row in _rows(jobs))
    for _ in range(3):
        assert jobs.retrieval_permit(1) is None
    assert [row["weights_seen"] for row in _rows(jobs) if "weights_seen" in row] == [True]


def test_a_snapshot_folder_that_cannot_be_listed_counts_as_not_on_disk(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    _snapshot(tmp_path, [*WHOLE, "model.safetensors"])

    def held(self: Path):
        raise PermissionError(13, "held by another program", str(self))

    monkeypatch.setattr(Path, "iterdir", held)
    assert retrieval_service.weights_cached("Org/Model") is False
