"""Names the runtime and the cognitive plane share.

They live outside both because LIVING-003 made the runtime import sai/cognition,
which already imported them from the runtime.
"""

from __future__ import annotations

#: The one workspace this runtime serves. Not a tenant registry, one
#: instance, one active workspace (FOUNDATION-CORR-001 §1).
DEFAULT_WORKSPACE_ID = "workspace.local-default"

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
]
