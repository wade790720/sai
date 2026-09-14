"""Shared typed errors (FOUNDATION-CORR-001).

PersistenceError: a durable write was requested (persist=True) and the disk
operation actually failed. Callers must not report success when this could
have been raised — silently swallowing a failed write is exactly the bug
this type exists to prevent. Carries safe, structural metadata only: no
paths, no content, no secrets.
"""

from __future__ import annotations


class AmbiguousReferenceError(ValueError):
    """A caller supplied a bare/unscoped identifier that matches more than one
    candidate. The contract is: never silently widen to "all matches" — the
    caller must either disambiguate (a scoped ref) or accept the error."""


class PersistenceError(RuntimeError):
    def __init__(self, *, subsystem: str, operation: str, path_category: str, cause: BaseException) -> None:
        self.subsystem = subsystem
        self.operation = operation
        self.path_category = path_category
        self.cause_type = type(cause).__name__
        super().__init__(
            f"{subsystem}.{operation} durable write failed (path_category={path_category}): {self.cause_type}"
        )
