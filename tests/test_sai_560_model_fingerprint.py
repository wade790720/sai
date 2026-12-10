"""The retrieval server names the files of its embedding model, so Sai can tell
vectors of repaired or updated files from the ones before (SAI-560)."""

from __future__ import annotations

import sys
import types

import pytest

from sai import retrieval_server

pytestmark = pytest.mark.quick

NAME = "Qwen/Qwen3-Embedding-0.6B"


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    folder = tmp_path / "models--Qwen--Qwen3-Embedding-0.6B" / "snapshots" / "commit-a"
    (folder / "1_Pooling").mkdir(parents=True)
    (folder / "config.json").write_text('{"hidden_size": 1024}')
    (folder / "model.safetensors").write_bytes(b"weights")
    (folder / "1_Pooling" / "config.json").write_text('{"pooling_mode_lasttoken": true}')
    hub = types.SimpleNamespace(try_to_load_from_cache=lambda repo, file: str(folder / file) if repo == NAME else None)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    return folder


def test_the_same_files_give_the_same_fingerprint(snapshot):
    assert retrieval_server.fingerprint(NAME) == retrieval_server.fingerprint(NAME) != ""


@pytest.mark.parametrize(
    "change",
    [
        lambda f: (f / "config.json").write_text('{"hidden_size": 1025}'),
        lambda f: (f / "1_Pooling" / "config.json").write_text('{"pooling_mode_mean_tokens": true}'),
        lambda f: (f / "model.safetensors").write_bytes(b"weightz"),
        lambda f: (f / "tokenizer_config.json").write_text("{}"),
    ],
)
def test_a_changed_small_or_large_file_changes_the_fingerprint(snapshot, change):
    before = retrieval_server.fingerprint(NAME)
    change(snapshot)
    assert retrieval_server.fingerprint(NAME) != before


def test_a_model_that_is_not_in_the_cache_has_no_fingerprint(snapshot):
    assert retrieval_server.fingerprint("BAAI/bge-m3") == ""
