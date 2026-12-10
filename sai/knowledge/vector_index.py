"""Vector index for hybrid retrieval: derived data, never the authority.

One folder per embedding model (`<provider>__<model>__<dim>`), so a model
change starts a new index; `drop_others` deletes the old one. One file,
`index.bin`: a JSON header line (version, provider, model, dim, one row per
indexed item with the sha256 of the text that was embedded), then rows x dim
float32 vectors of unit length. One file means one atomic replace: a stop in
the middle of a write leaves the earlier index. Deleting the folder loses
nothing: `sync` rebuilds it from the sources.

The model name alone does not name the vectors: repaired or updated files
under the same name give other ones. So the header's model is the name plus
`@<fingerprint>` when the embedding answer carries one (the sha256 of the
model's files), and an index another fingerprint made is foreign: emptied and
embedded again whole, like an index of another model.

Search is a brute-force dot product in plain Python.
shortcut: about 0.1 s per 2,000 rows of 512 dimensions; past roughly 20,000
rows a turn waits over a second, then move to numpy or an ANN index.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import threading
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from sai.models.embedding import Embedded

INDEX_VERSION = 1
#: Rows embedded per provider call.
BATCH = 10
#: The file is rewritten whole, so it is written every this many batches and when sync ends.
SAVE_EVERY = 20
_ROW_KEYS = {"bundle_id", "object_id", "source_id", "sha256"}

Key = tuple[Optional[str], str]  # (bundle_id, object_id) inside one workspace


@dataclass(frozen=True)
class IndexItem:
    key: Key
    source_id: Optional[str]
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SyncReport:
    embedded: int
    kept: int
    dropped: int
    pending: int  # still missing: `limit` was reached, or the vector had no direction


def _unit(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _has_direction(vec: Sequence[float]) -> bool:
    """Zeros, NaN and infinity point nowhere. A damaged model that still loads returned zeros."""
    return any(vec) and math.isfinite(sum(vec))


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "x"


class VectorIndex:
    def __init__(self, root: Path, *, provider: str, model: str, dim: int) -> None:
        self.provider, self.model, self.dim = provider, model, dim
        self.file = Path(root) / f"{_slug(provider)}__{_slug(model)}__{dim}" / "index.bin"
        #: The fingerprint of the model files that embedded every row; "" when they named none.
        self.fingerprint = ""
        self._data: tuple[list[dict], array] = self._load()
        self._no_direction: set[Key] = set()
        # A turn's search may adopt other model files while a build thread is inside sync: the fingerprint
        # and every read-modify-write of _data change together under this lock.
        self._lock = threading.RLock()
        self._emptied = False

    def _header(self, rows: list[dict]) -> dict:
        model = f"{self.model}@{self.fingerprint}" if self.fingerprint else self.model
        return {"version": INDEX_VERSION, "provider": self.provider, "model": model, "dim": self.dim, "rows": rows}

    def adopt(self, fingerprint: str) -> None:
        """Name the model files that answer now. Vectors other files made are not comparable, so the index empties."""
        with self._lock:
            if fingerprint != self.fingerprint:
                self._emptied = self._emptied or bool(self._data[0])
                self.fingerprint, self._data = fingerprint, ([], array("f"))

    def take_emptied(self) -> bool:
        """Whether `adopt` dropped rows since the last call, so the whole library needs embedding again."""
        with self._lock:
            emptied, self._emptied = self._emptied, False
            return emptied

    def _load(self) -> tuple[list[dict], array]:
        vectors = array("f")
        try:
            head, _, raw = self.file.read_bytes().partition(b"\n")
            header = json.loads(head)
        except (OSError, ValueError):
            return [], vectors
        rows = header.get("rows") if isinstance(header, dict) else None
        model = header.get("model") if isinstance(header, dict) else None
        if isinstance(model, str) and model.startswith(f"{self.model}@"):
            self.fingerprint = model[len(self.model) + 1 :]
        if (not isinstance(rows, list) or header != self._header(rows)
                or len(raw) != len(rows) * self.dim * 4
                or not all(isinstance(r, dict) and set(r) == _ROW_KEYS for r in rows)):
            return [], vectors
        vectors.frombytes(raw)
        good = [n for n in range(len(rows)) if _has_direction(vectors[n * self.dim : (n + 1) * self.dim])]
        if len(good) == len(rows):
            return rows, vectors
        kept = array("f")
        for n in good:
            kept.extend(vectors[n * self.dim : (n + 1) * self.dim])
        return [rows[n] for n in good], kept

    def _save(self) -> None:
        with self._lock:
            rows, vectors = self._data
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            header = json.dumps(self._header(rows), ensure_ascii=False).encode("utf-8")
            tmp.write_bytes(header + b"\n" + vectors.tobytes())
            os.replace(tmp, self.file)

    def drop_others(self) -> None:
        """Delete the index folders of other embedding models or dimensions beside this one.
        They are derived data that nothing reads any more."""
        for other in self.file.parent.parent.glob("*__*__*"):
            if other.is_dir() and other != self.file.parent:
                shutil.rmtree(other, ignore_errors=True)

    def __len__(self) -> int:
        return len(self._data[0])

    def missing(self, items: Iterable[IndexItem]) -> list[IndexItem]:
        have = {(r["bundle_id"], r["object_id"]): r["sha256"] for r in self._data[0]}
        return [i for i in items if have.get(i.key) != i.sha256]

    def sync(
        self,
        items: Sequence[IndexItem],
        embed: Optional[Callable[[list[str]], Embedded]] = None,
        limit: Optional[int] = None,
    ) -> SyncReport:
        """Make the index match `items`: drop rows whose item is gone or whose
        text changed, then embed what is missing (at most `limit` rows). When
        `embed` raises (budget used up, provider down) the error goes to the
        caller and the batches embedded before it are kept and written. An
        answer from other model files empties the index first (`adopt`)."""
        want = {i.key: i.sha256 for i in items}
        self._no_direction &= want.keys()
        with self._lock:
            rows, vectors = self._data
            keep = [n for n, r in enumerate(rows) if want.get((r["bundle_id"], r["object_id"])) == r["sha256"]]
            dropped = len(rows) - len(keep)
            if dropped:
                kept_vectors = array("f")
                for n in keep:
                    kept_vectors.extend(vectors[n * self.dim : (n + 1) * self.dim])
                self._data = ([rows[n] for n in keep], kept_vectors)
            # Items that came back with no direction go last, so a turn limit still reaches the items behind them.
            missing = sorted(self.missing(items), key=lambda i: i.key in self._no_direction)
        todo = missing if limit is None else missing[:limit]
        embedded, unsaved = 0, bool(dropped)
        try:
            for start in range(0, len(todo) if embed else 0, BATCH):
                batch = todo[start : start + BATCH]
                answer = embed([i.text for i in batch])
                new = answer.vectors
                if len(new) != len(batch) or any(len(v) != self.dim for v in new):
                    raise ValueError("embedding provider returned a wrong shape")
                # A vector of zeros, NaN or infinity is not stored: its item stays pending for the next sync.
                good = [(i, v) for i, v in zip(batch, new) if _has_direction(v)]
                self._no_direction = (self._no_direction | {i.key for i in batch}) - {i.key for i, _v in good}
                with self._lock:
                    self.adopt(answer.fingerprint)
                    rows, vectors = self._data
                    grown = array("f", vectors)
                    for _item, vec in good:
                        grown.extend(_unit(vec))
                    self._data = (
                        rows
                        + [
                            {"bundle_id": i.key[0], "object_id": i.key[1], "source_id": i.source_id, "sha256": i.sha256}
                            for i, _vec in good
                        ],
                        grown,
                    )
                embedded, unsaved = embedded + len(good), True
                if (start // BATCH + 1) % SAVE_EVERY == 0:
                    self._save()
                    unsaved = False
        finally:
            if unsaved:
                self._save()
        return SyncReport(embedded=embedded, kept=len(keep), dropped=dropped, pending=len(self.missing(items)))

    def search(self, query: Sequence[float], top_n: int, fingerprint: str = "") -> list[tuple[Key, float]]:
        """Cosine similarity, best first. `fingerprint` names the files that embedded `query`."""
        with self._lock:
            self.adopt(fingerprint)
            rows, vectors = self._data
        if len(query) != self.dim or not rows:
            return []
        q, dim = _unit(query), self.dim
        scored = [(sum(a * b for a, b in zip(q, vectors[n * dim:(n + 1) * dim])), n) for n in range(len(rows))]
        scored.sort(reverse=True)
        return [((rows[n]["bundle_id"], rows[n]["object_id"]), score) for score, n in scored[:top_n]]
