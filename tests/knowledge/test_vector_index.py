"""The vector index is derived data: it rebuilds from the items, follows text
changes, and a broken or foreign file is an empty index."""

import json
import threading
from array import array

import pytest

from sai.knowledge import vector_index
from sai.knowledge.vector_index import IndexItem, VectorIndex
from sai.models.embedding import Embedded

pytestmark = pytest.mark.quick


def _vectors(texts):
    """MOCK embedding: 4 numbers from the text, enough to tell items apart."""
    return [[float(len(t)), float(t.count("a")), float(t.count("b")), 1.0] for t in texts]


def _embed_from(fingerprint):
    """MOCK of a model whose files hash to `fingerprint`."""
    return lambda texts: Embedded(_vectors(texts), 0, fingerprint)


_embed = _embed_from("")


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
    hits = index.search(_vectors(["aaa"])[0], top_n=2)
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
    assert len(_index(tmp_path)) == 10


def test_a_limit_embeds_only_that_many(tmp_path):
    report = _index(tmp_path).sync(_items("a", "aa", "aaa"), _embed, limit=2)
    assert (report.embedded, report.pending) == (2, 1)


def test_without_an_embed_function_nothing_is_sent(tmp_path):
    report = _index(tmp_path).sync(_items("aaa"))
    assert (report.embedded, report.pending) == (0, 1)


def test_vectors_a_damaged_model_wrote_are_embedded_again_once_it_is_repaired(tmp_path):
    """A damaged weights file that still loads embedded everything as zeros; an index from then holds them."""
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed)
    head, _, _old = index.file.read_bytes().partition(b"\n")
    index.file.write_bytes(head + b"\n" + bytes(2 * 4 * 4))
    repaired = _index(tmp_path)
    report = repaired.sync(_items("aaa", "bbb"), _embed)
    assert (report.embedded, report.kept) == (2, 0)
    assert [key for key, _score in repaired.search(_vectors(["aaa"])[0], top_n=1)] == [("b1", "seg.0")]


@pytest.mark.parametrize("bad", [0.0, float("nan"), float("inf")])
def test_a_vector_with_no_direction_stays_pending_and_the_batches_after_it_are_embedded(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(vector_index, "BATCH", 1)

    def embed(texts):
        return Embedded([[bad] * 4 if t == "aaa" else v for t, v in zip(texts, _vectors(texts))], 0)

    index = _index(tmp_path)
    report = index.sync(_items("aaa", "bbb", "ab"), embed)
    assert (report.embedded, report.pending) == (2, 1)
    assert [i.text for i in _index(tmp_path).missing(_items("aaa", "bbb", "ab"))] == ["aaa"]


def test_an_item_with_no_direction_goes_last_so_a_turn_limit_reaches_the_items_behind_it(tmp_path, monkeypatch):
    monkeypatch.setattr(vector_index, "BATCH", 1)

    def embed(texts):
        return Embedded([[0.0] * 4 if t == "aaa" else v for t, v in zip(texts, _vectors(texts))], 0)

    index = _index(tmp_path)
    items = _items("aaa", "bbb", "ab")
    assert [index.sync(items, embed, limit=1).embedded for _turn in range(3)] == [0, 1, 1]
    assert [i.text for i in index.missing(items)] == ["aaa"]


def test_an_index_other_model_files_made_is_foreign_and_embedded_again_whole(tmp_path):
    """A repaired model gives other but non-zero vectors; the rows from before the repair are not mixed in."""
    _index(tmp_path).sync(_items("aaa", "bbb"), _embed_from("damaged"))
    repaired = _index(tmp_path)
    assert repaired.fingerprint == "damaged" and len(repaired) == 2
    assert repaired.search(_vectors(["aaa"])[0], 2, fingerprint="repaired") == []
    assert repaired.sync(_items("aaa", "bbb"), _embed_from("repaired")).embedded == 2
    reopened = _index(tmp_path)
    header = json.loads(reopened.file.read_bytes().partition(b"\n")[0])
    assert (header["version"], header["model"]) == (1, "m1@repaired")
    assert {frozenset(r) for r in header["rows"]} == {frozenset({"bundle_id", "object_id", "source_id", "sha256"})}
    assert len(reopened.search(_vectors(["aaa"])[0], 2, fingerprint="repaired")) == 2


def test_an_answer_from_other_model_files_during_sync_empties_the_index_first(tmp_path):
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed_from("damaged"))
    report = index.sync(_items("aaa", "bbb", "ab"), _embed_from("repaired"))
    assert (report.embedded, report.pending, len(index), index.fingerprint) == (1, 2, 1, "repaired")
    assert index.sync(_items("aaa", "bbb", "ab"), _embed_from("repaired")).embedded == 2


def test_a_deleted_item_leaves_the_no_direction_set(tmp_path):
    bad = IndexItem(key=("b1", "seg.bad"), source_id="s1", text="aaa")
    good = IndexItem(key=("b1", "seg.good"), source_id="s1", text="bbb")

    def embed(texts):
        return Embedded([[0.0] * 4 if t == "aaa" else v for t, v in zip(texts, _vectors(texts))], 0)

    index = _index(tmp_path)
    index.sync([bad, good], embed)
    assert bad.key in index._no_direction
    index.sync([good], embed)
    assert index._no_direction == set()


def test_an_index_written_before_the_model_named_its_files_still_loads(tmp_path):
    """Its model has no fingerprint: it serves a model that names none and is foreign to one that does."""
    rows = [
        {"bundle_id": "b1", "object_id": f"seg.{n}", "source_id": "s1", "sha256": i.sha256}
        for n, i in enumerate(_items("aaa", "bbb"))
    ]
    header = {"version": 1, "provider": "mock", "model": "m1", "dim": 4, "rows": rows}
    vectors = array("f", [x for v in _vectors(["aaa", "bbb"]) for x in vector_index._unit(v)])
    file = tmp_path / "mock__m1__4" / "index.bin"
    file.parent.mkdir()
    file.write_bytes(json.dumps(header).encode() + b"\n" + vectors.tobytes())
    old = _index(tmp_path)
    assert (len(old), old.fingerprint) == (2, "") and old.missing(_items("aaa", "bbb")) == []
    assert [k for k, _s in old.search(_vectors(["aaa"])[0], 1)] == [("b1", "seg.0")]
    assert old.sync(_items("aaa", "bbb"), _embed).embedded == 0
    old.adopt("local")
    assert old.sync(_items("aaa", "bbb"), _embed_from("local")).embedded == 2


def test_other_model_files_adopted_while_sync_writes_leave_no_old_vector(tmp_path, monkeypatch):
    """A turn's search adopts new files from another thread while the build thread is inside sync."""
    index = _index(tmp_path)
    index.sync(_items("aaa", "bbb"), _embed_from("old"))
    reached = threading.Event()

    class Announcing:
        """The index lock, telling the test when the turn thread waits for it."""

        def __init__(self, lock):
            self.lock = lock

        def __enter__(self):
            if threading.current_thread().name == "turn":
                reached.set()
            self.lock.acquire()

        def __exit__(self, *exc):
            self.lock.release()

    index._lock = Announcing(threading.RLock())
    turn = threading.Thread(target=lambda: (index.adopt("new"), reached.set()), name="turn")
    unit = vector_index._unit

    def unit_then_turn(vec):
        """Between reading the rows and writing them back, the turn adopts the new files."""
        if not turn.is_alive() and turn.ident is None:
            turn.start()
            assert reached.wait(10), "the turn thread neither adopted nor waited for the lock"
        return unit(vec)

    monkeypatch.setattr(vector_index, "_unit", unit_then_turn)
    index.sync(_items("aaa", "bbb", "ab"), _embed_from("old"))
    turn.join(10)
    assert (index.fingerprint, len(index)) == ("new", 0), "no vector of the old files is kept under the new ones"
    reopened = _index(tmp_path)
    assert reopened.fingerprint == "old" or len(reopened) == 0, "the file holds no old vector under the new files"
