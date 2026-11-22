"""The stores that hold "your data", their files, and how many rows each one skipped.

"Your data" is the first row of docs/handbook/reference/developer/data-safety.md: data
that cannot be rebuilt, only restored from a backup. A row the current code cannot read is
skipped, never fatal, so it stays on disk and drops out of every screen. This table is the
one list that Settings (GET /v1/settings/data-skips), the format test
(tests/test_data_compat.py) and its fixture generator (scripts/data_compat_fixtures.py) read.

Each entry reads what the store already counted when it loaded (`_load_stats`, owned by the
store), or asks a store that reads its file on every call to count now.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Optional

from sai.changes import ChangeLogStore
from sai.jsonl_store import newest_unreadable
from sai.runtime.letter import LetterStore

_log = logging.getLogger(__name__)


def _loaded(store: Any) -> int:
    return int(store._load_stats["skipped_lines"])


#: key -> (fixture name -> live file, skipped rows). The key is also the Settings label key.
STORES: dict[str, tuple[Callable[[Any], dict[str, Path]], Callable[[Any], int]]] = {
    "conversations": (
        lambda c: {"conversations-threads.jsonl": c.conversations._threads_file(),
                   "conversations-messages.jsonl": c.conversations._messages_file()},
        lambda c: _loaded(c.conversations)),
    "personal_context": (lambda c: {"personal_context.jsonl": c.personal_context.file_path()},
                         lambda c: _loaded(c.personal_context)),
    "about_you": (lambda c: {"about_you.jsonl": c.about_you.file_path(),
                             "about_you_settings.jsonl": c.about_you.settings_path()},
                  lambda c: _loaded(c.about_you)),
    # One runtime serves one Workspace, so only its own two portrait files are counted.
    "portrait": (lambda c: {"portrait.jsonl": c.portrait.store.tenant_files(c.workspace_id)["portrait"],
                            "portrait+runs.jsonl": c.portrait.store.tenant_files(c.workspace_id)["portrait_runs"]},
                 lambda c: c.portrait.store.skipped_lines(c.workspace_id)),
    "highlights": (lambda c: {"highlights.jsonl": c.excerpts.file_path()}, lambda c: _loaded(c.excerpts)),
    "memory": (lambda c: {"memory.jsonl": c.memory._file()}, lambda c: _loaded(c.memory)),
    "outcomes": (lambda c: {"outcomes.jsonl": c.outcomes._file()}, lambda c: _loaded(c.outcomes)),
    "reviews": (lambda c: {"reviews.jsonl": c.reviews._file()}, lambda c: _loaded(c.reviews)),
    "proposals": (lambda c: {"proposals.jsonl": c.proposals._file()}, lambda c: _loaded(c.proposals)),
    "narratives": (lambda c: {"narratives.jsonl": c.narratives._file()}, lambda c: _loaded(c.narratives)),
    "skills": (lambda c: {"skills.jsonl": c.skills.file_path()}, lambda c: _loaded(c.skills)),
    "regions": (lambda c: {"regions.jsonl": c.domain_candidates.file_path()},
                lambda c: _loaded(c.domain_candidates)),
    "placements": (lambda c: {"placements.jsonl": c.domain_placements.file_path()},
                   lambda c: _loaded(c.domain_placements)),
    "region_signals": (lambda c: {"region_signals.jsonl": c.world.domain_signals.file_path()},
                       lambda c: _loaded(c.world.domain_signals)),
    "changes": (lambda c: {"changes.jsonl": ChangeLogStore().path},
                lambda c: int(ChangeLogStore().query(tenant_id=c.workspace_id)["skipped_lines"])),
    "letters": (lambda c: {"letters.jsonl": LetterStore().path}, lambda c: LetterStore().skipped_lines()),
    "growth_candidates": (lambda c: {"growth_candidates.jsonl": c.growth.candidates._file()},
                          lambda c: _loaded(c.growth.candidates)),
    "growth_events": (lambda c: {"growth_events.jsonl": c.growth.growth._file()},
                      lambda c: _loaded(c.growth.growth)),
    "source_aliases": (lambda c: {"source_aliases.jsonl": c.source_aliases.file_path()},
                       lambda c: _loaded(c.source_aliases)),
    "shelves": (lambda c: {"shelves.jsonl": c.library.file}, lambda c: c.library.skipped_lines()),
    "provider_settings": (lambda c: {"provider_settings.json": c.router.settings.path},
                          lambda c: int(c.router.settings.skipped_files)),
    "extension_pairing": (lambda c: {"extension_pairing.json": c.capture._dir / "pairing.json"},
                          lambda c: int(c.capture.stats()["skipped_files"])),
}


def skipped(core: Any) -> dict[str, int]:
    """Only the stores that skipped at least one row: Settings shows nothing when all are 0."""
    counts = {key: _count(key, count, core) for key, (_files, count) in STORES.items()}
    return {key: n for key, n in counts.items() if n}


#: key -> (the copy this start made, the live file). Only whole-file stores keep a copy aside.
_KEPT: dict[str, Callable[[Any], tuple[Optional[Path], Optional[Path]]]] = {
    "provider_settings": lambda c: (c.router.settings.kept_aside, c.router.settings.path),
    "extension_pairing": lambda c: (c.capture.kept_aside, c.capture._dir / "pairing.json"),
}


def kept(core: Any) -> dict[str, str]:
    """Where a whole-file store that did not load keeps a copy of its original bytes, by store key.

    A copy from an earlier start counts too: after a save and a restart the file loads again,
    and Settings must still point at the old bytes until the Owner dismisses the line.
    """
    found: dict[str, str] = {}
    for key, lookup in _KEPT.items():
        try:
            aside, live = lookup(core)
            aside = aside or (newest_unreadable(live) if live else None)
        except Exception:  # noqa: BLE001 — one store that cannot be looked up must not hide the others
            _log.exception("data_compat: could not look up the kept copy of %s", key)
            continue
        if aside:
            found[key] = str(aside)
    return found


def _count(key: str, count: Callable[[Any], int], core: Any) -> int:
    try:
        return count(core)
    except Exception:  # noqa: BLE001 — one store that cannot be counted must not hide the others
        _log.exception("data_compat: could not count skipped rows of %s", key)
        return 1  # at least one row could not be read
