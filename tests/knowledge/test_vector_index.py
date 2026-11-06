"""The vector index is derived data: it rebuilds from the items, follows text
changes, and a broken or foreign file is an empty index."""

import pytest

from sai.knowledge.vector_index import IndexItem, VectorIndex

pytestmark = pytest.mark.quick


def _embed(texts):
    """MOCK embedding: 4 numbers from the text, enough to tell items apart."""
    return [[float(len(t)), float(t.count("a")), float(t.count("b")), 1.0] for t in texts]


def _items(*texts):
    return [IndexItem(key=("b1", f"seg.{n}"), source_id="s1", text=t) for n, t in enumerate(texts)]


def _index(tmp_path, model="m1"):
    return VectorIndex(tmp_path, provider="mock", model=model, dim=4)


def test_sync_embeds_only_what_is_missing_and_survives_reload(tmp_path):
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return _embed(texts)

    index = _index(tmp_path)
    report = index.sync(_items("aaa", "bbb"), embed)
    assert (report.embedded, report.kept, report.dropped, report.pending) == (2, 0, 0, 0)

    reloaded = _index(tmp_path)
    report = reloaded.sync(_items("aaa", "bbb", "ab"), embed)
    assert (report.embedded, report.kept) == (1, 2)
    assert calls == [["aaa", "bbb"], ["ab"]]


def test_changed_text_is_re_embedded_and_a_removed_item_is_dropped(tmp_path):
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed)
    report = index.sync(_items("aaaa"), _embed)
    assert (report.embedded, report.dropped) == (1, 2)
    assert len(_index(tmp_path)) == 1


def test_search_returns_the_closest_item_first(tmp_path):
    index = _index(tmp_path)
    index.sync(_items("aaaa", "bbbb"), _embed)
    hits = index.search(_embed(["aaa"])[0], top_n=2)
    assert [key for key, _score in hits] == [("b1", "seg.0"), ("b1", "seg.1")]
    assert hits[0][1] > hits[1][1]


def test_another_model_has_its_own_index(tmp_path):
    _index(tmp_path, "m1").sync(_items("aaa"), _embed)
    assert len(_index(tmp_path, "m2")) == 0
    assert len(_index(tmp_path, "m1")) == 1


def test_dropping_the_others_deletes_the_index_of_an_earlier_model(tmp_path):
    old = _index(tmp_path, "m1")
    old.sync(_items("aaa"), _embed)
    (tmp_path / "not-an-index").mkdir()
    new = _index(tmp_path, "m2")
    new.sync(_items("aaa"), _embed)
    new.drop_others()
    assert not old.file.parent.exists() and new.file.exists() and (tmp_path / "not-an-index").exists()


def _damage_bytes(data: bytes) -> bytes:
    return data[:-3]


def _damage_row(data: bytes) -> bytes:
    return data.replace(b'"bundle_id"', b'"bundle"', 1)


def _damage_model(data: bytes) -> bytes:
    return data.replace(b'"model": "m1"', b'"model": "m9"', 1)


@pytest.mark.parametrize("damage", [_damage_bytes, _damage_row, _damage_model, lambda data: b"not an index"])
def test_a_damaged_or_foreign_index_is_empty_and_rebuilds(tmp_path, damage):
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed)
    changed = damage(index.file.read_bytes())
    assert changed != index.file.read_bytes()
    index.file.write_bytes(changed)
    broken = _index(tmp_path)
    assert len(broken) == 0 and broken.search([1.0, 0.0, 0.0, 0.0], 3) == []
    assert broken.sync(_items("aaa", "bbb"), _embed).embedded == 2
    assert len(_index(tmp_path)) == 2


def test_a_write_that_stopped_half_way_leaves_the_earlier_index(tmp_path):
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed)
    index.file.with_suffix(".tmp").write_bytes(b"half a file")
    assert len(_index(tmp_path)) == 2


def test_a_failed_embed_call_keeps_the_earlier_batches(tmp_path):
    items = [IndexItem(key=("b1", f"seg.{n}"), source_id="s1", text="a" * (n + 1)) for n in range(15)]

    def embed(texts):
        if len(texts) < 10:
            raise RuntimeError("budget used up")
        return _embed(texts)

    index = _index(tmp_path)
    with pytest.raises(RuntimeError):
        index.sync(items, embed)
    assert len(index) == 10 and len(index.missing(items)) == 5
    assert len(_index(tmp_path)) == 10  # and they are on disk


def test_a_limit_embeds_only_that_many(tmp_path):
    report = _index(tmp_path).sync(_items("a", "aa", "aaa"), _embed, limit=2)
    assert (report.embedded, report.pending) == (2, 1)


def test_without_an_embed_function_nothing_is_sent(tmp_path):
    report = _index(tmp_path).sync(_items("aaa"))
    assert (report.embedded, report.pending) == (0, 1)
