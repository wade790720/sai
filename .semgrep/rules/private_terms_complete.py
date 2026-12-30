"""Examples for private_terms_complete.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file."""

import logging
import sys
from typing import Any

_log = logging.getLogger(__name__)


def _private_texts_open(core: Any) -> list[str] | None:
    texts: list[str] = []
    # ruleid: private-terms-store-unreadable
    try:
        texts += core.claims.all_wordings()
    except Exception as exc:
        _log.warning("claim store unreadable: %s", type(exc).__name__)
    return texts


def _private_texts_closed(core: Any) -> list[str] | None:
    # ok: private-terms-store-unreadable
    try:
        return list(core.claims.all_wordings())
    except Exception as exc:
        _log.warning("claim store unreadable; no web search this run: %s", type(exc).__name__)
        return None


def _private_texts_error_goes_on(core: Any) -> list[str]:
    # ok: private-terms-store-unreadable
    try:
        return list(core.claims.all_wordings())
    except OSError:
        _log.warning("claim store unreadable; no web search this run")
        raise


def _private_texts_new_error(core: Any) -> list[str]:
    # ok: private-terms-store-unreadable
    try:
        return list(core.claims.all_wordings())
    except OSError as exc:
        raise RuntimeError("claim store unreadable") from exc


def _private_texts_open_unless_strict(core: Any, strict: bool) -> list[str]:
    texts: list[str] = []
    # ruleid: private-terms-store-unreadable
    try:
        texts += core.claims.all_wordings()
    except OSError:
        if strict:
            raise
        _log.warning("claim store unreadable")
    return texts


def _private_texts_open_unless_strict_named(core: Any, strict: bool) -> list[str]:
    texts: list[str] = []
    # ruleid: private-terms-store-unreadable
    try:
        texts += core.claims.all_wordings()
    except OSError as exc:
        if strict:
            raise RuntimeError("claim store unreadable") from exc
        _log.warning("claim store unreadable: %s", type(exc).__name__)
    return texts


def _private_texts_open_if_the_last_step_is_an_if(core: Any, strict: bool) -> list[str] | None:
    texts: list[str] = []
    # ruleid: private-terms-store-unreadable
    try:
        texts += core.claims.all_wordings()
    except OSError:
        _log.warning("claim store unreadable")
        if strict:
            return None
    return texts


def _private_texts_closed_in_both_cases(core: Any, strict: bool) -> list[str] | None:
    # ok: private-terms-store-unreadable
    try:
        return list(core.claims.all_wordings())
    except OSError:
        if strict:
            raise
        _log.warning("claim store unreadable; no web search this run")
        return None


def _private_texts_closed_after_a_note(core: Any, strict: bool) -> list[str] | None:
    # ok: private-terms-store-unreadable
    try:
        return list(core.claims.all_wordings())
    except OSError as exc:
        if strict:
            _log.warning("claim store unreadable")
        raise RuntimeError("claim store unreadable") from exc


def _private_texts_open_for_two_errors(core: Any) -> list[str]:
    texts: list[str] = []
    # ruleid: private-terms-store-unreadable
    try:
        texts += core.claims.all_wordings()
    except (OSError, ValueError):
        texts = []
    return texts


def _private_texts_open_before_an_else(core: Any) -> list[str]:
    # ruleid: private-terms-store-unreadable
    try:
        texts = list(core.claims.all_wordings())
    except OSError:
        texts = []
    else:
        _log.info("claim store read")
    return texts


def _private_texts_open_for_one_of_two(core: Any) -> list[str] | None:
    # ruleid: private-terms-store-unreadable
    try:
        texts = list(core.claims.all_wordings())
    except KeyError:
        return None
    except (OSError, ValueError):
        texts = []
    return texts


def _private_texts_closed_for_two_errors(core: Any) -> list[str] | None:
    # ok: private-terms-store-unreadable
    try:
        texts = list(core.claims.all_wordings())
    except (OSError, ValueError):
        _log.warning("claim store unreadable; no web search this run")
        return None
    else:
        return texts


def _private_texts_new_error_before_an_else(core: Any) -> list[str]:
    # ok: private-terms-store-unreadable
    try:
        texts = list(core.claims.all_wordings())
    except (OSError, ValueError) as exc:
        raise RuntimeError("claim store unreadable") from exc
    else:
        return texts


def _private_titles_cut(core: Any) -> list[str]:
    # ruleid: private-terms-cut-short
    active = core.personal_context.list_active(workspace_id=core.workspace_id, strict=True)
    # ruleid: private-terms-cut-short
    return [i.title for i in active] + [r["request"] for r in core.research.store.list(limit=500)]


def _private_labels_cut(core: Any) -> list[str]:
    # ruleid: private-terms-cut-short
    signals = core.signals.list_recent(workspace_id=core.workspace_id)
    # ruleid: private-terms-cut-short
    return [s.label for s in signals] + [d.label for d in core.domains.list_all(limit=500)]


def _private_titles_whole(core: Any) -> list[str]:
    # ok: private-terms-cut-short
    active = core.personal_context.list_active(workspace_id=core.workspace_id, limit=sys.maxsize, strict=True)
    return [i.title for i in active]


def _private_titles_from_stores_without_a_cut(core: Any) -> list[str]:
    # ok: private-terms-cut-short
    items = core.personal_context.list_all(workspace_id=core.workspace_id)
    # ok: private-terms-cut-short
    claims = core.claims.list()
    # ok: private-terms-cut-short
    placements = core.placements.list_all(workspace_id=core.workspace_id, limit=None)
    return [str(row) for row in [*items, *claims, *placements]]


def recent_titles(core: Any) -> list[str]:
    # ok: private-terms-cut-short
    return [i.title for i in core.personal_context.list_active(workspace_id=core.workspace_id)]


def private_mode_on(settings: dict[str, Any]) -> bool:
    # ok: private-terms-store-unreadable
    try:
        return bool(settings["private"])
    except KeyError:
        return False
