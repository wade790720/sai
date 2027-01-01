"""The requests to a model that are about sources. Each asks again before it leaves whether the person took one of its
sources away meanwhile (ADR-138 point 7)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

from sai.knowledge.auto_growth_guard import PromptChanged, _Guard
from sai.knowledge.job_requests import _Counted
from sai.knowledge.region_names import RegionNames


class TakenAway(RuntimeError):
    """No request leaves: the person took away one of its sources."""


class StillInUse:
    """A router for one run over these sources. It asks again before each request, because the person can take one of
    them away while the run is sending. `region` and `name`: the region whose name the requests hold."""

    def __init__(self, router: Any, library: Any, source_ids: Iterable[str], region: str = "", name: str = "") -> None:
        self._router, self._library, self._ids = router, library, list(source_ids)
        self._region, self._name = region, name

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, *args: Any, **kwargs: Any) -> Any:
        if self._library.taken_away(self._ids):
            raise TakenAway
        if self._name and RegionNames(self._library).taken_back(self._region, self._name):
            raise TakenAway
        return self._router.generate_request(*args, **kwargs)


class PromptInUse:
    """A router for a request that names other sources than its own. The prompt is built each time it leaves, for a
    retry and for the next model too, and once more when a choice was made while it waited for a lock.
    `taken` says what is taken away now."""

    def __init__(self, router: Any, taken: Callable[[], set[str]], build: Callable[[], str]) -> None:
        self._router, self._taken, self._prompt = router, taken, build
        self._seen: set[str] = set()
        if isinstance(router, (_Guard, _Counted)):
            router.unchanged = lambda: self._taken() == self._seen

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, request: Any, **kwargs: Any) -> Any:
        from sai.models.provider_chain import JSON_ONLY_HINT

        while True:
            self._seen = self._taken()
            prompt = self._prompt()
            if request.prompt.endswith(JSON_ONLY_HINT):
                prompt = f"{prompt}\n{JSON_ONLY_HINT}"
            try:
                return self._router.generate_request(replace(request, prompt=prompt), **kwargs)
            except PromptChanged:
                continue


class RowsInUse(PromptInUse):
    """A router for one request about many sources, each a row with its `id`. `rows` are the ones the last request was
    about, without the sources the person took away meanwhile."""

    def __init__(self, router: Any, library: Any, rows: list[dict[str, Any]], build: Callable[[Any], Any]) -> None:
        super().__init__(router, library.all_taken_away, self._of_rows)
        self._library, self.rows, self._build = library, rows, build

    def _of_rows(self) -> str:
        out = self._library.taken_away([row["id"] for row in self.rows])
        self.rows = [row for row in self.rows if row["id"] not in out]
        if not self.rows:
            raise TakenAway
        return str(self._build(self.rows).prompt)


def changes_in_use(library: Any, changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The change-log rows a model may read: none about a source the person took away, and none about a concept that
    only such sources gave, because its summary holds the title or the name. Nor one that names a region after a
    Personal file."""
    out, gone = library.all_taken_away() | library.gone_concepts(), library.withdrawn_refs(library.workspace_id)
    regions = RegionNames(library)
    return [
        row
        for row in changes
        if row.get("subject_id") not in out
        and not ((refs := set(row.get("refs") or [])) and refs <= gone)
        and not regions.tells(str(row.get("summary") or row.get("text") or ""))
    ]
