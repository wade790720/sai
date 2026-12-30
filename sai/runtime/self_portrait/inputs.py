"""What 「Sai 認識的你」 is written from, and whether each cite still stands now (ADR-120 point 2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sai.knowledge.personal_only import personal_only
from sai.runtime.self_portrait.schema import (
    AUTHOR_USER,
    CONFIRMED,
    CONFIRMED_CHARS,
    CONVERSATION,
    GUESS,
    GUESS_CHARS,
    ITEM_CHARS,
    LOCALES,
    MESSAGE_CHARS,
    MESSAGES_CHARS,
    PAGE_CHARS,
    PAGE_SECTION_CHARS,
    PREVIOUS_CHARS,
    SELF_PAGE,
    Cite,
    Cursor,
    PortraitVersion,
    Proposal,
    Section,
    Sentence,
    clip,
    locale_of,
    sha,
)
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE


def is_settled(item: Any) -> bool:
    from sai.runtime.self_document import is_settled as settled

    return settled(item)


def page_quotes(note: Any) -> list[str]:
    """Each section of the person's page as Sai quotes it, in page order."""
    if note is None or not note.markdown.strip():
        return []
    from sai.runtime.about_you import split_sections

    quotes = (clip("\n".join(p for p in (sec.title, sec.body) if p), PAGE_SECTION_CHARS)
              for sec in split_sections(note.markdown))
    return [q for q in quotes if q]


class Checker:
    """Whether each cite still stands, and the label of each sentence, for one tenant at one moment."""

    def __init__(self, core: Any, tenant_id: str) -> None:
        self.core = core
        self.tenant_id = tenant_id
        self.page_on = core.about_you.reading_enabled(tenant_id)
        self._quotes: set[str] | None = None

    def item(self, cite: Cite) -> Any:
        item = self.core.personal_context.get(cite.id) if cite.kind == "pc" else None
        return item if item is not None and item.workspace_id == self.tenant_id and item.status == "active" else None

    def message(self, cite: Cite) -> Any:
        if cite.kind != "msg":
            return None
        message = self.core.conversations.get_message(cite.id)
        thread = self.core.conversations.get_thread(message.thread_id) if message is not None else None
        if (message is None or thread is None or message.role != "USER" or message.workspace_id != self.tenant_id
                or thread.workspace_id != self.tenant_id or thread.status == "DELETED"):
            return None
        return message

    def quotes(self) -> set[str]:
        """The quotes of the page as it is now; empty while the page switch is off."""
        if self._quotes is None:
            self._quotes = (set(page_quotes(self.core.about_you.latest_version(self.tenant_id)))
                            if self.page_on else set())
        return self._quotes

    def ok(self, cite: Cite) -> bool:
        if cite.kind == "pc":
            return self.item(cite) is not None
        if cite.kind == "msg":
            return self.message(cite) is not None
        return cite.quote in self.quotes()

    def visible(self, sentence: Sentence) -> bool:
        return all(self.ok(c) for c in sentence.cites)

    def stands(self, proposal: Proposal | None) -> bool:
        return proposal is not None and bool(proposal.cites) and all(self.ok(c) for c in proposal.cites)

    def basis(self, sentence: Sentence) -> str:
        """The strictest label any cite gives: the person's page, then a guess, then a message, else confirmed."""
        if any(c.kind == "page" for c in sentence.cites):
            return SELF_PAGE
        items = [self.item(c) for c in sentence.cites if c.kind == "pc"]
        items = [i for i in items if i is not None]
        if any(not is_settled(i) for i in items):
            return GUESS
        if any(getattr(i, "lifecycle", "") == "ADMITTED" for i in items):
            return CONVERSATION
        if any(c.kind == "msg" for c in sentence.cites):
            return CONVERSATION
        return CONFIRMED

    def failed_keys(self, version: PortraitVersion | None) -> list[str]:
        if version is None:
            return []
        cites = [c for s in version.sections for t in s.sentences for c in t.cites]
        cites += [c for s in version.sections if s.proposal for c in s.proposal.cites]
        return sorted({c.key for c in cites if not self.ok(c)})


@dataclass
class Inputs:
    locale: str
    lines: list[str]
    codes: dict[str, Cite]
    #: What each coded input says now, so a proposal key changes when the content does, not only the id.
    identities: dict[Cite, str]
    #: Codes of the previous version's sentences that may be kept: s1 -> (section id, sentence).
    previous: dict[str, tuple[str, Sentence]]
    #: Sections the person wrote, by id; the model may only propose new text for them.
    locked: dict[str, Section]
    #: Sections Sai wrote when the prompt was made.
    sai_ids: set[str]
    cursor: Cursor | None
    #: Messages are left after the cursor, so the next run has new material even with no new input.
    more: bool
    empty: bool
    #: pc cites whose item is ADMITTED, so a new sentence ranks like a message.
    admitted: frozenset[Cite] = frozenset()


def eligible_messages(core: Any, tenant_id: str) -> list[Any]:
    return core.conversations.user_messages(tenant_id)


def _within_budget(messages: list[Any]) -> list[Any]:
    chosen: list[Any] = []
    used = 0
    for m in messages:
        n = min(len(m.content), MESSAGE_CHARS)
        if chosen and used + n > MESSAGES_CHARS:
            break
        chosen.append(m)
        used += n
    return chosen


def _pick_messages(
    messages: list[Any], order: list[str], cursor: Cursor | None
) -> tuple[list[Any], Cursor | None, bool]:
    if cursor is None:
        chosen = list(reversed(_within_budget(list(reversed(messages)))))
        more = False
    else:
        pending = cursor.pending(messages, order)
        chosen = _within_budget(pending)
        more = len(chosen) < len(pending)
    if not chosen:
        return [], cursor, more
    last = chosen[-1].created_at
    same = [m.id for m in chosen if m.created_at == last]
    if cursor is not None and cursor.at == last:
        same = list(cursor.ids_at) + [i for i in same if i not in cursor.ids_at]
    return chosen, Cursor(last, tuple(same)), more


def gather(core: Any, tenant_id: str, latest: PortraitVersion | None, locale: str) -> Inputs:
    checker = Checker(core, tenant_id)
    codes: dict[str, Cite] = {}
    identities: dict[Cite, str] = {}
    admitted: set[Cite] = set()
    lines: list[str] = [PORTRAIT_PROMPT_HEAD.rstrip("\n")]

    kept = personal_only(core.library).kept_notes
    active = [i for i in core.personal_context.list_active(workspace_id=tenant_id, limit=10**9) if i.id not in kept]
    confirmed_n = 0
    confirmed_used = 0
    for label, items in (
        ("Confirmed:", [i for i in active if is_settled(i) and i.lifecycle != "ADMITTED"]),
        ("Admitted:", [i for i in active if i.lifecycle == "ADMITTED"]),
    ):
        block = []
        for item in items:
            text = clip(f"{item.title}: {item.content}", ITEM_CHARS)
            if confirmed_used + len(text) > CONFIRMED_CHARS:
                break
            confirmed_used += len(text)
            confirmed_n += 1
            code = f"c{confirmed_n}"
            codes[code] = Cite("pc", id=item.id)
            content = sha([item.title, item.content])
            identities[codes[code]] = f"pc:{item.id}@{item.updated_at}:{item.lifecycle}:{content}"
            if item.lifecycle == "ADMITTED":
                admitted.add(codes[code])
            block.append(f"[{code}] {text}")
        if block:
            lines += [label, *block]
    guess_block: list[str] = []
    guess_used = 0
    for item in (i for i in active if not is_settled(i) and i.lifecycle != "REJECTED"):
        text = clip(f"{item.title}: {item.content}", ITEM_CHARS)
        if guess_used + len(text) > GUESS_CHARS:
            break
        guess_used += len(text)
        code = f"g{len(guess_block) + 1}"
        codes[code] = Cite("pc", id=item.id)
        content = sha([item.title, item.content])
        identities[codes[code]] = f"pc:{item.id}@{item.updated_at}:{item.lifecycle}:{content}"
        guess_block.append(f"[{code}] {text}")
    if guess_block:
        lines += ["Guesses:", *guess_block]

    messages = eligible_messages(core, tenant_id)
    order = [m.id for m in core.conversations.all_messages(tenant_id)]
    chosen, cursor, more = _pick_messages(messages, order, latest.cursor if latest else None)
    if chosen:
        lines.append("Conversation (the person's own words):")
        for n, m in enumerate(chosen, 1):
            codes[f"m{n}"] = Cite("msg", id=m.id, thread_id=m.thread_id)
            identities[codes[f"m{n}"]] = f"msg:{m.id}"
            lines.append(f"[m{n}] {m.created_at[:10]} {clip(m.content, MESSAGE_CHARS)}")

    if checker.page_on:
        note = core.about_you.latest_version(tenant_id)
        page_block: list[str] = []
        used = 0
        for quote in page_quotes(note):
            if used + len(quote) > PAGE_CHARS:
                continue
            used += len(quote)
            code = f"p{len(page_block) + 1}"
            codes[code] = Cite("page", version_id=note.version_id, quote=quote)
            identities[codes[code]] = f"page:{note.version_id}"
            page_block.append(f"[{code}] {quote}")
        if page_block:
            lines += [f"Notes the person wrote (page version {note.version_id}):", *page_block]

    previous: dict[str, tuple[str, Sentence]] = {}
    locked: dict[str, Section] = {}
    sai_ids: set[str] = set()
    if latest is not None and latest.sections:
        block, used = ["Previous version:"], 0
        for sec in latest.sections:
            if sec.author == AUTHOR_USER:
                locked[sec.id] = sec
                text = clip(sec.text, 600)
                used += len(text)
                block += [f"§{sec.id} 「{sec.heading}」 locked", f"  {text}"]
                continue
            sai_ids.add(sec.id)
            block.append(f"§{sec.id} 「{sec.heading}」")
            for sentence in sec.sentences:
                if (
                    not checker.visible(sentence)
                    or kept.intersection(c.id for c in sentence.cites)
                    or used + len(sentence.text) > PREVIOUS_CHARS
                ):
                    continue
                used += len(sentence.text)
                code = f"s{len(previous) + 1}"
                previous[code] = (sec.id, sentence)
                block.append(f"  [{code}] {sentence.text}")
        lines += block

    empty = not (codes or previous or locked)
    return Inputs(
        locale=locale,
        lines=lines,
        codes=codes,
        identities=identities,
        previous=previous,
        locked=locked,
        sai_ids=sai_ids,
        cursor=cursor,
        more=more,
        empty=empty,
        admitted=frozenset(admitted),
    )


def has_material(core: Any, tenant_id: str) -> bool:
    """Something to write from: an item, a message, or the person's page while it may be read."""
    kept = personal_only(core.library).kept_notes
    if any(i.id not in kept for i in core.personal_context.list_active(workspace_id=tenant_id, limit=10**9)):
        return True
    if eligible_messages(core, tenant_id):
        return True
    if core.about_you.reading_enabled(tenant_id):
        note = core.about_you.latest_version(tenant_id)
        return note is not None and bool(note.markdown.strip())
    return False


def digest_parts(core: Any, tenant_id: str) -> dict[str, Any]:
    """What the article is written from. Locale is left out: switching language never rewrites it.
    A deleted chat's messages are not eligible, so deleting one changes this."""
    items = sorted((i.id, i.updated_at, i.lifecycle, i.status)
                   for i in core.personal_context.list_active(workspace_id=tenant_id, limit=10**9))
    messages = sha(sorted(m.id for m in eligible_messages(core, tenant_id)))
    on = core.about_you.reading_enabled(tenant_id)
    note = core.about_you.latest_version(tenant_id) if on else None
    return {"items": items, "messages": messages, "page": "off" if not on else (note.version_id if note else "none")}


def input_digest(core: Any, tenant_id: str, parts: dict[str, Any], version: PortraitVersion | None) -> str:
    """The parts, plus the cites of `version` that no longer stand (a deleted chat, a removed item)."""
    return sha({**parts, "failed": Checker(core, tenant_id).failed_keys(version)})


PORTRAIT_PROMPT_HEAD = "PORTRAIT INPUTS\n"

PORTRAIT_SYSTEM = """You write "What Sai knows about you": a short article about one person, for that person.
Write in {language}. Address the person as {you}.
Use only the numbered inputs below. Never invent a fact.
Every new sentence lists the codes of the inputs it rests on.
- [cN] confirmed statements. You may state them plainly.
- [gN] Sai's unconfirmed guesses. Write them as guesses.
- [mN] things the person said. Only the person's words count; Sai's replies are not evidence.
- [pN] the person's own notes. They are not verified. A sentence that cites [pN] must begin with
  "{you_wrote}" and must not state the note as a fact.
Group the article into 2 to 8 sections with short headings you choose.
The previous version follows. To keep one of its sentences unchanged, list its code [sN] in "keep";
do not copy it. Keep a section's id when you keep its topic.
Sections marked locked were written by the person. Return a locked section only when you suggest
new text for it: give its id, "propose": true and your sentences. The person decides.
No advice, no instructions, no lists inside sentences.
Return JSON only:
{{"title": "...", "sections": [{{"id": "sec_..." or null, "heading": "...", "keep": ["s1"],
  "sentences": [{{"text": "...", "cites": ["c1", "m3"]}}], "propose": false}}]}}"""


def system_prompt(locale: str) -> str:
    locale = locale_of(locale)
    system = PORTRAIT_SYSTEM.format(**LOCALES[locale])
    return f"{system}\n{ZH_TW_PROSE_STYLE}" if locale == "zh-TW" else system
