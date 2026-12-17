"""Names the runtime and the cognitive plane share.

They live outside both because LIVING-003 made the runtime import sai/cognition,
which already imported them from the runtime.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: The one workspace this runtime serves. Not a tenant registry, one
#: instance, one active workspace (FOUNDATION-CORR-001 §1).
DEFAULT_WORKSPACE_ID = "workspace.local-default"


@dataclass(frozen=True)
class WorkspaceScope:
    """The workspace a read may return.

    A row whose workspace_id is missing, blank or null belongs to
    workspace.local-default. Reading with this value does not rewrite the row.
    """

    workspace_id: str

    def owns(self, row: Mapping[str, Any]) -> bool:
        raw = row.get("workspace_id")
        stamped = raw.strip() if isinstance(raw, str) else ""
        return (stamped or DEFAULT_WORKSPACE_ID) == self.workspace_id


#: Proposed, nothing has judged it.
CANDIDATE_STATUS = "CANDIDATE"
#: Recorded from something that actually happened.
OBSERVED_STATUS = "OBSERVED"
#: A human said yes. Terminal.
CONFIRMED_STATUS = "CONFIRMED"
#: A human said no. Terminal, and never resurfaced as support for anything.
REJECTED_STATUS = "REJECTED"

__all__ = [
    "CANDIDATE_STATUS",
    "CONFIRMED_STATUS",
    "DEFAULT_WORKSPACE_ID",
    "OBSERVED_STATUS",
    "REJECTED_STATUS",
    "WorkspaceScope",
]
