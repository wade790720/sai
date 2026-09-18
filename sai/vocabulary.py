"""Names both the runtime and the cognitive plane have to agree on.

These are not behaviour. They are the handful of strings that mean the same
thing everywhere in Sai, and they live here because putting them anywhere else
makes one half of the system import the other.

WHY THIS MODULE EXISTS
----------------------
`DEFAULT_WORKSPACE_ID` was defined in `sai/runtime/personal_context.py` and the
candidate lifecycle in `sai/runtime/learning.py`, because those were the first
places that needed them. `sai/cognition` then imported both — deliberately,
to avoid inventing a second vocabulary for the same ideas — and that was fine
until LIVING-003 made the runtime import the cognitive plane back. Two halves
importing each other is a circular import, and the reason it happened is that
a shared vocabulary had been living inside one of the participants.

Both original modules re-export from here, so every existing import still
works and nothing had to be renamed.
"""

from __future__ import annotations

#: The one workspace this runtime serves. Not a tenant registry — one
#: instance, one active workspace (FOUNDATION-CORR-001 §1).
DEFAULT_WORKSPACE_ID = "workspace.local-default"

# --- candidate lifecycle ---------------------------------------------------
#
# Used by Learned Experience (CASE/PATTERN/PROCEDURE) and by Knowledge
# Candidates alike. One vocabulary: two parts of a system that disagree about
# what "confirmed" means will eventually act on the disagreement.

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
