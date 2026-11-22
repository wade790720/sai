"""Personal Universe, the top-level cognitive container (LIVING-001 §1/§2).

A region is a Domain candidate and membership is a Domain placement, so this
container keeps no region list of its own.

Sai is single-tenant, but every stored object carries owner_id, workspace_id
and universe_id now, because adding ownership to stored objects later would
mean rewriting them. `workspace_id` is the DEFAULT_WORKSPACE_ID that
PersonalContext, Memory and Proposals already stamp. `universe_id` is derived
from the workspace, so an object already on disk gets its universe on read
with no migration.
"""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator

from sai.vocabulary import DEFAULT_WORKSPACE_ID

DEFAULT_OWNER_ID = "local-user"
DEFAULT_UNIVERSE_ID = "universe.personal-default"

_WORKSPACE_PREFIX = "workspace."
_UNIVERSE_PREFIX = "universe."
_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


class UniverseError(ValueError):
    """Raised when universe identity is invalid."""


def universe_id_for_workspace(workspace_id: str) -> str:
    """Map a workspace id to its universe id.

    The default workspace maps to `universe.personal-default`, the name the
    product uses, not `universe.local-default`.
    """
    raw = str(workspace_id or "").strip()
    if not raw:
        raise UniverseError("workspace_id must not be empty")
    if raw == DEFAULT_WORKSPACE_ID:
        return DEFAULT_UNIVERSE_ID
    suffix = raw[len(_WORKSPACE_PREFIX):] if raw.startswith(_WORKSPACE_PREFIX) else raw
    suffix = _SAFE_ID.sub("-", suffix).strip("-.")
    if not suffix:
        raise UniverseError(f"workspace_id has no usable identifier: {workspace_id!r}")
    return f"{_UNIVERSE_PREFIX}{suffix}"


class UniverseRef(BaseModel):
    """The owner, workspace and universe ids as one value.

    Every cognitive write takes this, and refs are compared with `matches()`.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    owner_id: str = DEFAULT_OWNER_ID
    workspace_id: str = DEFAULT_WORKSPACE_ID
    universe_id: str = DEFAULT_UNIVERSE_ID

    @field_validator("owner_id", "workspace_id", "universe_id")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("identity fields must be non-empty")
        return text

    @classmethod
    def for_workspace(cls, workspace_id: str, *, owner_id: str = DEFAULT_OWNER_ID) -> "UniverseRef":
        return cls(
            owner_id=owner_id,
            workspace_id=workspace_id,
            universe_id=universe_id_for_workspace(workspace_id),
        )

    @classmethod
    def default(cls) -> "UniverseRef":
        return cls()

    def matches(self, other: "UniverseRef") -> bool:
        return (
            self.owner_id == other.owner_id
            and self.workspace_id == other.workspace_id
            and self.universe_id == other.universe_id
        )

    def consistent(self) -> bool:
        """True when universe_id is the one derived from workspace_id.

        A ref that fails was built by hand from mismatched parts, which is
        what a cross-workspace write looks like.
        """
        try:
            return self.universe_id == universe_id_for_workspace(self.workspace_id)
        except UniverseError:
            return False


class PersonalUniverse(BaseModel):
    """A workspace's knowledge universe.

    Nothing stores it: `resolve(ref)` derives it from the ref, so no universe
    has to be created before knowledge is written.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    owner_id: str
    workspace_id: str
    title: str = "Personal Universe"

    @classmethod
    def resolve(cls, ref: Optional[UniverseRef] = None) -> "PersonalUniverse":
        ref = ref or UniverseRef.default()
        return cls(id=ref.universe_id, owner_id=ref.owner_id, workspace_id=ref.workspace_id)

    @property
    def ref(self) -> UniverseRef:
        return UniverseRef(
            owner_id=self.owner_id, workspace_id=self.workspace_id, universe_id=self.id
        )
