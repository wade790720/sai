from __future__ import annotations

from pathlib import Path
from typing import Any, Union

import yaml
from pydantic import ValidationError

from sai.knowledge.models import KnowledgeBundle
from sai.knowledge.validator import KnowledgeValidationError, validate_all

try:
    # libyaml, when PyYAML was built with it, parses several times faster than the Python loader.
    from yaml import CSafeLoader as _SafeLoader
except ImportError:
    from yaml import SafeLoader as _SafeLoader


class KnowledgeLoadError(ValueError):
    pass


PathLike = Union[str, Path]


def load_knowledge_bundle(
    path: PathLike,
    *,
    validate: bool = True,
) -> KnowledgeBundle:
    """Load a YAML knowledge bundle into typed models.

    IDs are taken from the file as authored. This function does not mint random IDs.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise KnowledgeLoadError(f"knowledge bundle not found: {file_path}")

    try:
        raw = yaml.load(file_path.read_text(encoding="utf-8"), Loader=_SafeLoader)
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
    """Parse an in-memory dict into KnowledgeBundle.

    Canonical bundles MUST include an explicit ``scope`` (K-002.3).
    Missing scope is rejected, no silent default assignment.
    """
    if "scope" not in data:
        raise KnowledgeLoadError(
            f"malformed knowledge objects in {source}: missing required field "
            "'scope' (KnowledgeBundle must declare kind + id; no silent default)"
        )

    scope_raw = data.get("scope")
    if isinstance(scope_raw, dict):
        kind_val = str(scope_raw.get("kind", "")).strip().lower()
        if kind_val in ("kernel", "template"):
            raise KnowledgeLoadError(
                f"malformed knowledge objects in {source}: invalid scope.kind "
                f"'{scope_raw.get('kind')}': KERNEL and TEMPLATE cannot own "
                "Knowledge Universe content"
            )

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
    return bundle.model_dump(mode="json")
