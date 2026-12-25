"""The staged files of a Library's sources: ingestion runs under one staging root, one Workspace at a time."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from sai.knowledge.models import Source
from sai.vocabulary import DEFAULT_WORKSPACE_ID

_SOURCE_PREFIX = "source.ingest."


def _run_id(source_id: str) -> str | None:
    if not isinstance(source_id, str) or not source_id.startswith(_SOURCE_PREFIX):
        return None
    run_id = source_id[len(_SOURCE_PREFIX) :]
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        return None
    return run_id


def _file_inside(root: Path, *parts: str) -> Path | None:
    """That file, or None. An id comes from an address, so it can hold a null character or be longer than a name."""
    try:
        base = root.resolve()
        path = base.joinpath(*parts).resolve()
        return path if base in path.parents and path.is_file() else None
    except (OSError, ValueError):
        return None


def read_bundle_source(path: Path) -> Source | None:
    """The first source of a staged bundle, or None when the file is missing or damaged."""
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    sources = data.get("sources") if isinstance(data, dict) else None
    if not sources:
        return None
    try:
        return Source.model_validate(sources[0])
    except (TypeError, ValueError):
        return None


class StagedSources:
    """A run staged for another Workspace is absent."""

    def __init__(self, workspace_id: str, root: Path) -> None:
        self.workspace_id = workspace_id
        self.root = root
        self._owners: dict[str, str | None] = {}

    def _owner(self, run_id: str) -> str | None:
        if run_id in self._owners:
            return self._owners[run_id]
        path = _file_inside(self.root, run_id, "manifest.json")
        if path is None:
            return None
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            scope = manifest.get("requested_destination_scope") or {}
        except (OSError, ValueError, AttributeError):
            return None
        workspace = isinstance(scope, dict) and scope.get("kind") == "workspace" and scope.get("id")
        owner = str(scope["id"]) if workspace else None
        self._owners[run_id] = owner
        return owner

    def file(self, source_id: str, name: str) -> Path | None:
        """The path of one file of this source's run, or None when it is not there or not this Workspace's."""
        run_id = _run_id(source_id)
        if run_id is None or (self._owner(run_id) or DEFAULT_WORKSPACE_ID) != self.workspace_id:
            return None
        return _file_inside(self.root, run_id, name)

    def source(self, source_id: str) -> Source | None:
        path = self.file(source_id, "staged_bundle.yaml")
        return None if path is None else read_bundle_source(path)
