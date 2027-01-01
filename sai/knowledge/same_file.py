"""Whether two PDFs are one file, where only the person can say (ADR-150, ADR-175)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from sai.knowledge.taken_away import _PREFIX, _SAME_FILE, _Originals, drive_file


def possible_copies(library: Any, source_id: str) -> dict[str, tuple[str, set[str]]]:
    """The PDFs that may be a copy of this document, of which only the person can say whether they are, each with the
    Drive import that kept no SHA-256 and the SHA-256 it has if the person says yes.

    A PDF from Google Drive may be one when it matches no file and has the size of a file from the computer in the
    document, or is a scan with its text: one source for each Drive file. When this source is itself such an import, a
    file from the computer may be one in the same way, also when several have the size and the text of a scan."""
    held = library.held(library.workspace_id)
    ids = set(library.whole_document(source_id))
    mine = {held[run] for sid in ids if (run := sid.removeprefix(_PREFIX)) in held}
    rows, originals = library._current_map(), _Originals(library)
    others = [
        sid
        for sid in dict.fromkeys([*rows, *sorted(library._active_ids())])
        if sid not in ids and not rows.get(sid, {}).get("withdrawn")
    ]
    found: dict[str, tuple[str, tuple[str, set[str]]]] = {}
    for sid in others if mine else ():
        source = library._find_source(sid)
        if not (name := drive_file(source)) or originals.shas(sid):
            continue
        if shas := library.same_size(source, mine) | (originals.same_text(source) & mine):
            found[name] = sid, (sid, shas)
    name = drive_file(library._find_source(source_id))
    for one in sorted(ids) if name else ():
        source = library._find_source(one)
        if drive_file(source) != name or originals.sure(one):
            continue
        open_ = originals.same_text(source) | library.same_size(source, held.values())
        for sid in others:
            if (sha := held.get(sid.removeprefix(_PREFIX), "")) in open_:
                found.setdefault(sha, (sid, (one, {sha})))
    return dict(found.values())


def same_text_in_use(library: Any, source_id: str) -> list[str]:
    """The files that 停用 on this source left in use although they have the text of it: their bytes are not the same,
    so they are other files, and the person hears of them."""
    if source_id not in library.off_ids():
        return []
    text = (getattr(library._find_source(source_id), "metadata", None) or {}).get("content_hash")
    return [
        sid
        for sid in sorted(library._active_ids())
        if text and (getattr(library._find_source(sid), "metadata", None) or {}).get("content_hash") == text
    ]


class CopiesChanged(ValueError):
    """One of the PDFs the person ticked is no longer in question."""


@contextmanager
def the_same_file(library: Any, source_id: str, copies: Iterable[str]) -> Iterator[None]:
    """The person says that these PDFs are this document, together with a choice about it. The choice is stored inside
    this block and reaches them. The answer is kept only after it, as the SHA-256 of the Drive import, so a choice that
    fails leaves none behind."""
    with library._lock:
        ticked = set(copies)
        found = possible_copies(library, source_id) if ticked else {}
        if ticked and not ticked <= {*found, *library.whole_document(source_id)}:
            raise CopiesChanged
        shas: dict[str, set[str]] = {}
        for sid, own in (found[one] for one in sorted(ticked) if one in found):
            shas.setdefault(sid, set()).update(own)
        before = library.picked
        library.picked = before | {sid: before.get(sid, frozenset()) | own for sid, own in shas.items()}
        try:
            yield
        except BaseException:
            library.picked = before
            raise
        for sid, own in shas.items():
            for sha in sorted(own):
                # by "sai": the last row of the owner is the choice, and one without `withdrawn` would end the delete
                library._append(sid, by="sai", reason=_SAME_FILE, original_sha256=sha)
