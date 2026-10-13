"""K-002 prototype galaxies — TEST FIXTURE ONLY (KNOWLEDGE-SEED-001 / ADR-058).

Marketing / Psychology / Anthropology were design examples for the 3D prototype.
They are not shipped to any Universe; tests that need a governed galaxy use these.
"""

from sai.cognition.universe import Galaxy, GalaxyStatus, PersonalUniverse, UniverseRef

PROTOTYPE_GALAXIES: tuple[Galaxy, ...] = tuple(
    Galaxy(id=f"galaxy.{name.lower()}", label=name, status=GalaxyStatus.SEED,
           knowledge_ref=f"domain.{name.lower()}", description="K-002 prototype example (test fixture).")
    for name in ("Marketing", "Psychology", "Anthropology")
)
PROTOTYPE_GALAXY_IDS = frozenset(g.id for g in PROTOTYPE_GALAXIES)


def universe_with_prototypes(ref: UniverseRef | None = None) -> PersonalUniverse:
    return PersonalUniverse.resolve(ref).model_copy(update={"galaxies": list(PROTOTYPE_GALAXIES)})
