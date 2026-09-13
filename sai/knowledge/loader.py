"""Load KnowledgeBundle from YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Union

import yaml
from pydantic import ValidationError

from sai.knowledge.models import KnowledgeBundle
from sai.knowledge.validator import KnowledgeValidationError, validate_all


class KnowledgeLoadError(ValueError):
    """Raised when a knowledge YAML file cannot be loaded into a valid bundle."""


PathLike = Union[str, Path]


def load_knowledge_bundle(
    path: PathLike,
    *,
    validate: bool = True,
) -> KnowledgeBundle:
    """Load a YAML knowledge bundle into typed models.

    IDs are taken from the file as authored — this function does not mint random IDs.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise KnowledgeLoadError(f"knowledge bundle not found: {file_path}")

    try:
        raw = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise KnowledgeLoadError(f"invalid YAML in {file_path}: {exc}") from exc

    if raw is None:
        raise KnowledgeLoadError(f"empty knowledge bundle: {file_path}")
    if not isinstance(raw, dict):
        raise KnowledgeLoadError(
            f"knowledge bundle root must be a mapping, got {type(raw).__name__}"
        )

    return parse_knowledge_dict(raw, validate=validate, source=str(file_path))


def parse_knowledge_dict(
    data: dict[str, Any],
    *,
    validate: bool = True,
    source: str = "<dict>",
) -> KnowledgeBundle:
    """Parse an in-memory dict into KnowledgeBundle."""
    try:
        bundle = KnowledgeBundle.model_validate(data)
    except ValidationError as exc:
        raise KnowledgeLoadError(f"malformed knowledge objects in {source}: {exc}") from exc

    if validate:
        try:
            validate_all(bundle)
        except KnowledgeValidationError as exc:
            raise KnowledgeLoadError(str(exc)) from exc

    return bundle


def dump_knowledge_bundle(bundle: KnowledgeBundle) -> dict[str, Any]:
    """Serialize bundle to a plain dict (for deterministic round-trips)."""
    return bundle.model_dump(mode="json")
