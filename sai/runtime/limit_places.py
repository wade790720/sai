"""The limits on the body that come on top of the ones select_relevant_context chose. The choice itself knows nothing of
them, so they can push nothing out (ADR-160)."""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import chain, zip_longest
from typing import TYPE_CHECKING, NamedTuple

from sai.runtime.context_words import BODY_LIMIT
from sai.text_fold import fold_script

if TYPE_CHECKING:
    from sai.runtime.personal_context import PersonalContextItem

#: At most this many limits are added, each with at most this many characters, its title included.
ADDED, ADDED_CHARS = 2, 300
#: A question about food and the body wants this many limits of each kind.
EACH_KIND = 2
MARKER = "[truncated]"
_STOP = re.compile(r"[。！？；!?;\n]|\.\s")
#: How much of a very long sentence counts as stating the limit, on each side of the word that names it.
_AROUND = 80


class SureLimit(NamedTuple):
    """A limit that is known without the yes of Sai."""

    marked: bool  #: by the person
    named: bool  #: by its words, or marked
    clear: bool  #: clearly of one kind
    cosine: float  #: to the question
    to_food: float  #: how much closer it is to food than to the body
    both: bool  #: near to the examples of both kinds
    id: str

    @property
    def surety(self) -> tuple[bool, bool, bool, float]:
        return self.marked, self.named, self.clear, self.cosine


class Bearing(dict[str, float]):
    """What HybridRetriever.bearing says of each item, by id, and what may be added to the choice made from that."""

    about_both: bool = False
    sure: list[SureLimit]  #: the surest first

    def __init__(self) -> None:
        super().__init__()
        self.sure = []


def _stated(item: PersonalContextItem) -> tuple[int, int] | None:
    """Where the sentence with the first word that names a limit begins and ends in the title, a line break and the
    content."""
    text = f"{item.title}\n{item.content}"
    word = BODY_LIMIT.search(fold_script(text))
    if word is None:
        return None
    begin = max((stop.end() for stop in _STOP.finditer(text, 0, word.start())), default=0)
    stop = _STOP.search(text, word.end())
    return max(begin, word.start() - _AROUND), min(stop.start() if stop else len(text), word.end() + _AROUND)


def _came_with_its_limit(chosen: PersonalContextItem, item: PersonalContextItem) -> bool:
    if (chosen.title, chosen.content) == (item.title, item.content):
        return True
    stated = _stated(item)
    return stated is not None and f"{item.title}\n{item.content}"[slice(*stated)] in f"{chosen.title}\n{chosen.content}"


def _cut(item: PersonalContextItem) -> PersonalContextItem | None:
    """The entry in ADDED_CHARS characters with the sentence that states the limit, or None when that is not known."""
    if len(item.title) + len(item.content) <= ADDED_CHARS:
        return replace(item)
    stated = _stated(item)
    if stated is None:
        return None
    title = item.title[: ADDED_CHARS // 4]
    begin, end = (max(0, at - len(item.title) - 1) for at in stated)
    room = ADDED_CHARS - len(title) - len(MARKER)
    if end <= room:
        text = item.content[:room] + MARKER
    elif len(item.content) - begin <= room:
        text = MARKER + item.content[-room:]
    else:
        text = MARKER + item.content[begin : begin + room - len(MARKER)] + MARKER
    cut = replace(item, title=title, content=text)
    return cut if _came_with_its_limit(cut, item) else None


def added_limits(
    bearing: Bearing, chosen: list[PersonalContextItem], items: dict[str, PersonalContextItem]
) -> list[PersonalContextItem]:
    """What a question about food or the body still lacks. About both: for a kind with fewer than EACH_KIND marked or named
    limits among `chosen`, its surest. Then, for any of them, the limits that the examples of both kinds know."""
    here = {i.id for i in chosen if i.id in items and _came_with_its_limit(i, items[i.id])}
    cuts = {x.id: cut for x in bearing.sure if x.id in items and (cut := _cut(items[x.id]))}
    sure = [x for x in bearing.sure if x.id in here or x.id in cuts]
    lacking = []
    for side in (1, -1) if bearing.about_both else ():
        kind = [x for x in sure if x.to_food * side > 0]
        if sum(x.named and x.id in here for x in kind) < EACH_KIND:
            lacking.append([x for x in kind[:EACH_KIND] if x.id not in here])
    # The first of each kind goes before the second of any.
    in_turn = [
        x for turn in zip_longest(*lacking) for x in sorted(filter(None, turn), key=lambda x: x.surety, reverse=True)
    ]
    wanted = dict.fromkeys(x.id for x in chain(in_turn, (x for x in sure if x.both)) if x.id not in here)
    return [cuts[item_id] for item_id in list(wanted)[:ADDED]]
