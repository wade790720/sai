"""Which region names a model may read (ADR-158). Sai names a region after the files it was proposed from. When all of
those files were taken away and one of them is Personal, the name goes to no model until the person renames the region.
The screen keeps it and says where it comes from. Each request that holds a region name takes the name from here."""

from __future__ import annotations

from typing import Any

from sai.jsonl_store import read_jsonl_safe
from sai.knowledge.independence import is_folder_key
from sai.knowledge.personal_only import PersonalOnly, personal_only

_PROPOSAL, _SOURCE = "proposal:", "source:"
#: What a change row says before the name of a region.
_BEFORE_NAME = ("New domain: ", "Accepted domain: ", "Rejected domain: ", "Moved to ", "Sai placed it in ")


def _origin(region: Any) -> list[str] | None:
    """The observations that gave the region its first name, when they name files. None when the person named it or a
    conversation gave it. An empty list: the row does not say."""
    seen = [str(ref) for ref in region.observation_refs or []]
    proposed = [ref for ref in seen if ref.startswith(_PROPOSAL)]
    if (region.metadata or {}).get("renamed_by") or (region.explicit_user_named and seen and not proposed):
        return None
    files = proposed + [ref for ref in seen if ref.startswith(_SOURCE)]
    return None if seen and not files else files


class RegionNames:
    """For one request: it reads the choices once."""

    def __init__(self, library: Any, personal: PersonalOnly | None = None) -> None:
        from sai.runtime.domain_candidate import normalize_label

        self._library, self._normal = library, normalize_label
        self._theirs: dict[str, Any] = {}
        self.kept: set[str] = set()
        store = getattr(library, "domains", None)
        if store is None:
            return
        self._personal = personal or personal_only(library)
        rows = store.list_all(workspace_id=library.workspace_id) if self._personal.sources else []
        asked = {row.id: (row, seen) for row in rows if (seen := _origin(row)) is not None}
        proposals = self._proposals() if any(seen for _row, seen in asked.values()) else []
        #: The regions whose first name came from files that were taken away, one of them as Personal.
        self._theirs = {rid: row for rid, (row, seen) in asked.items() if self._left(row, seen, proposals)}
        #: Those that the person has not renamed: no model reads their name.
        self.kept = {rid for rid, row in self._theirs.items() if not row.display_name}

    def _proposals(self) -> list[dict[str, Any]]:
        rows, _stats = read_jsonl_safe(self._library.file.parent / "proposals.jsonl")
        return [row for row in rows if isinstance(row, dict) and row.get("source_id")]

    def _left(self, region: Any, seen: list[str], proposals: list[dict[str, Any]]) -> bool:
        """Also when no row says which files gave the name: a Personal file may be one of them."""
        given = {ref.removeprefix(_PROPOSAL) for ref in seen if ref.startswith(_PROPOSAL)}
        label = self._normal(region.label)
        ids = {
            str(row["source_id"])
            for row in proposals
            if row.get("id") in given or self._normal((row.get("to") or {}).get("new_region") or "") == label
        }
        keys = {ref.removeprefix(_SOURCE) for ref in seen if ref.startswith(_SOURCE)}
        keys = {key for key in keys if not is_folder_key(key)}  # it names a folder, so not which file gave the name
        if not ids and not keys:
            return True
        gone: set[str] = self._library.withdrawn_refs(self._library.workspace_id) if keys else set()
        if not keys <= gone:
            return False
        personal = self._personal.among(ids)
        return bool(personal or self._personal.gave(keys)) and ids <= personal | self._library.taken_away(ids)

    def for_models(self) -> dict[str, str]:
        """The names of the active regions that a model may read, in the order the regions were made."""
        names: dict[str, str] = self._library.region_index().names
        return {rid: name for rid, name in names.items() if rid not in self.kept}

    def said(self, region_id: str, name: str) -> str | None:
        """What a request calls this region. A page left open since before a rename still has the old name."""
        if region_id in self.kept:
            return None
        return self.for_models().get(region_id) or (None if region_id in self._theirs else name)

    def taken_back(self, region_id: str, name: str) -> bool:
        """Whether a run that began with this name of the region may not send it again: such a file gave it, and it is
        not the name that a model may read now. The rename ends `kept`, and the run still holds the old name."""
        row, held = self._theirs.get(region_id), self._normal(name)
        if row is None or held not in map(self._normal, (row.label, *row.aliases)):
            return False
        return self._normal(self.for_models().get(region_id) or "") != held

    def tells(self, text: str) -> bool:
        """Whether this text of a change row holds a name that such a file gave, also of a region renamed since."""
        if not self._theirs:
            return False
        labels = {self._normal(one) for row in self._theirs.values() for one in (row.label, *row.aliases)}
        return any(text.startswith(say) and self._normal(text.removeprefix(say)) in labels for say in _BEFORE_NAME)


def names_for_models(library: Any) -> dict[str, str]:
    return RegionNames(library).for_models()


def not_theirs(library: Any, region_id: str, name: str) -> str:
    """`name` as a run hands it to `taken_back`: empty once the person named the region. A name the person gave, also
    the same one, is theirs, and no choice about a file takes it back."""
    store = getattr(library, "domains", None)
    row = None if store is None else store.get(region_id, workspace_id=library.workspace_id)
    return "" if row is None or row.display_name else name


def kept_regions(library: Any) -> set[str]:
    """The regions whose name comes from a Personal file, and that the person has not renamed."""
    return RegionNames(library).kept
