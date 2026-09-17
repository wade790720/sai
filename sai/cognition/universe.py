"""Personal Universe — the top-level cognitive container (LIVING-001 §1/§2).

Until now the top of the knowledge hierarchy was three hardcoded strings in
an export script: Marketing, Psychology, Anthropology, invented for the 3D
scene as `synthetic_domains` and never present in the domain model at all.
That made two things impossible to say. There was nowhere to record that a
fourth domain had emerged, and nowhere to record whose knowledge it was.

A Personal Universe is the container a workspace's knowledge lives in, and
the three existing domains become seed galaxies inside it rather than the
only shape the universe can ever have.

OWNERSHIP
---------
Sai is not multi-tenant and this task does not make it so. But the identity
triple has to exist now, because retrofitting ownership onto stored objects
later is the destructive rewrite this module is here to avoid.

    owner_id      who the knowledge belongs to      local-user
    workspace_id  which workspace produced it       workspace.local-default
    universe_id   which universe it lives in        universe.personal-default

`workspace_id` is NOT re-invented here — it is the same DEFAULT_WORKSPACE_ID
that PersonalContext, Memory and Proposals already stamp, so one workspace
means one thing everywhere.

`universe_id` is DERIVED from the workspace rather than stored alongside it
(`universe_id_for_workspace`). Every object already on disk therefore has a
correct universe the moment it is read, with no migration, no backfill and
no default-to-someone-else's-universe hazard.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

DEFAULT_OWNER_ID = "local-user"
DEFAULT_UNIVERSE_ID = "universe.personal-default"

_WORKSPACE_PREFIX = "workspace."
_UNIVERSE_PREFIX = "universe."
_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


class UniverseError(ValueError):
    """Raised when universe identity or galaxy state is invalid."""


def universe_id_for_workspace(workspace_id: str) -> str:
    """Deterministic workspace → universe mapping.

    Derivation rather than storage is what keeps LIVING-001 non-destructive:
    a MemoryRecord written months ago resolves to the right universe on read,
    so no existing row has to be rewritten to gain one.

    The default workspace keeps the readable `universe.personal-default`
    rather than `universe.local-default`, because that is the name the
    product uses for it.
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
    """The ownership triple, carried as ONE object.

    Passing three loose strings is how a call site ends up validating two of
    them and forgetting the third. Every cognitive write takes this instead,
    and `matches()` is the only comparison anything should use.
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
        """Does universe_id agree with the workspace it claims to come from?

        A ref that fails this was assembled by hand from mismatched parts —
        the shape a cross-workspace write attempt actually takes.
        """
        try:
            return self.universe_id == universe_id_for_workspace(self.workspace_id)
        except UniverseError:
            return False


class GalaxyStatus(str, Enum):
    """How a galaxy came to be part of the universe.

    SEED     shipped with the product (Marketing / Psychology / Anthropology)
    ACTIVE   promoted by a human from a proposal
    PROPOSED a GalaxyPromotion candidate exists; NOT part of the universe yet
    """

    SEED = "SEED"
    ACTIVE = "ACTIVE"
    PROPOSED = "PROPOSED"


class Galaxy(BaseModel):
    """A top-level domain inside a Personal Universe.

    `knowledge_ref` points at the existing `domain.*` id the 3D scene and the
    layout config already use, so a galaxy is a model-level name for
    something the product already draws rather than a parallel second
    vocabulary.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    status: GalaxyStatus = GalaxyStatus.ACTIVE
    knowledge_ref: Optional[str] = None
    description: Optional[str] = None

    @field_validator("id", "label")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("galaxy id and label must be non-empty")
        return text


# The three domains the product already ships. They are seeds, not the set of
# valid top-level domains — that assumption is exactly what LIVING-001 removes.
SEED_GALAXIES: tuple[Galaxy, ...] = (
    Galaxy(
        id="galaxy.marketing",
        label="Marketing",
        status=GalaxyStatus.SEED,
        knowledge_ref="domain.marketing",
        description="Seed domain shipped with Sai.",
    ),
    Galaxy(
        id="galaxy.psychology",
        label="Psychology",
        status=GalaxyStatus.SEED,
        knowledge_ref="domain.psychology",
        description="Seed domain shipped with Sai.",
    ),
    Galaxy(
        id="galaxy.anthropology",
        label="Anthropology",
        status=GalaxyStatus.SEED,
        knowledge_ref="domain.anthropology",
        description="Seed domain shipped with Sai.",
    ),
)


class PersonalUniverse(BaseModel):
    """A workspace's knowledge universe.

    Resolved, not stored: `PersonalUniverse.resolve(ref)` returns the same
    universe for the same workspace every time, so nothing has to be created
    before knowledge can be written. A persisted form can be added later
    without changing any caller — that is why galaxies are a field rather
    than a module-level constant.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    owner_id: str
    workspace_id: str
    title: str = "Personal Universe"
    galaxies: list[Galaxy] = Field(default_factory=lambda: list(SEED_GALAXIES))

    @classmethod
    def resolve(cls, ref: Optional[UniverseRef] = None) -> "PersonalUniverse":
        ref = ref or UniverseRef.default()
        return cls(id=ref.universe_id, owner_id=ref.owner_id, workspace_id=ref.workspace_id)

    @property
    def ref(self) -> UniverseRef:
        return UniverseRef(
            owner_id=self.owner_id, workspace_id=self.workspace_id, universe_id=self.id
        )

    def galaxy(self, galaxy_id: str) -> Optional[Galaxy]:
        for g in self.galaxies:
            if g.id == galaxy_id:
                return g
        return None

    def seed_galaxy_ids(self) -> list[str]:
        return [g.id for g in self.galaxies if g.status == GalaxyStatus.SEED]
