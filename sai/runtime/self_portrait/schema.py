"""The stored shape of 「Sai 認識的你」: versions, sections, sentences, cites and model runs."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

SCHEMA_VERSION = 1

CONFIRMED_CHARS = 6_000
GUESS_CHARS = 2_000
ITEM_CHARS = 240
MESSAGES_CHARS = 12_000
MESSAGE_CHARS = 1_000
PAGE_CHARS = 4_000
PAGE_SECTION_CHARS = 400
PREVIOUS_CHARS = 3_000

MAX_SECTIONS = 8
MAX_SENTENCES = 8
SENTENCE_CHARS = 200
ARTICLE_CHARS = 3_000
TITLE_CHARS = 80
HEADING_CHARS = 60
USER_SECTION_CHARS = 4_000
#: Twice the article's 3,000 characters: the JSON, the codes and the keep lists come on top of the text, and a real
#: run with 3,000 tokens was cut off (finish reason length) on the 3-month data volume.
MAX_TOKENS = 6_000

#: What every chat turn carries (ADR-120 point 6).
CONTEXT_CHARS = 1_000

WRITE_EVERY = timedelta(hours=24)
FAILURE_COOLDOWN = timedelta(hours=1)
CHECK_EVERY_S = 600.0
CALL_TIMEOUT_S = 180.0

AUTHOR_SAI, AUTHOR_USER = "SAI", "USER"
KIND_SAI_RUN, KIND_USER_EDIT = "SAI_RUN", "USER_EDIT"
KIND_PROPOSAL_ACCEPTED, KIND_PROPOSAL_DISMISSED = "PROPOSAL_ACCEPTED", "PROPOSAL_DISMISSED"

#: Read-time labels of a sentence, strictest first (see Checker.basis).
SELF_PAGE, GUESS, CONVERSATION, CONFIRMED = "SELF_PAGE", "GUESS", "CONVERSATION", "CONFIRMED"

TRIGGERS = ("open", "button", "schedule")
WRITTEN = "written"
#: Outcomes of a model call that wrote nothing; each starts the failure cooldown.
FAILED_OUTCOMES = ("model_failed", "invalid_reply", "all_dropped")

LOCALES: dict[str, dict[str, str]] = {
    "zh-TW": {"language": "Traditional Chinese (zh-TW)", "you": "你", "you_wrote": "你寫到"},
    "en": {"language": "English", "you": "you", "you_wrote": "You wrote"},
}
DEFAULT_LOCALE = "zh-TW"

#: A tenant id becomes a file name, so only these characters, and never a leading dot.
TENANT_ID = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}$")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str, n: int = 8) -> str:
    return f"{prefix}_{uuid4().hex[:n]}"


def sha(value: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def locale_of(value: Any) -> str:
    return value if value in LOCALES else DEFAULT_LOCALE


def clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass(frozen=True)
class Cite:
    """kind pc: a Personal Context item; msg: one of the person's own messages; page: a quote of 「你認識的你」."""

    kind: str
    id: str = ""
    thread_id: str = ""
    version_id: str = ""
    quote: str = ""

    @property
    def key(self) -> str:
        return f"page:{self.version_id}" if self.kind == "page" else f"{self.kind}:{self.id}"

    def row(self) -> dict[str, Any]:
        if self.kind == "pc":
            return {"kind": "pc", "id": self.id}
        if self.kind == "msg":
            return {"kind": "msg", "id": self.id, "thread_id": self.thread_id}
        return {"kind": "page", "version_id": self.version_id, "quote": self.quote}

    @staticmethod
    def from_row(row: Any) -> Cite | None:
        if not isinstance(row, dict):
            return None
        kind = row.get("kind")
        if kind in ("pc", "msg") and row.get("id"):
            return Cite(kind, id=str(row["id"]), thread_id=str(row.get("thread_id") or ""))
        if kind == "page" and row.get("version_id"):
            return Cite("page", version_id=str(row["version_id"]), quote=str(row.get("quote") or ""))
        return None


def cites_from_rows(rows: Any) -> tuple[Cite, ...]:
    return tuple(c for c in (Cite.from_row(r) for r in (rows if isinstance(rows, list) else [])) if c is not None)


@dataclass(frozen=True)
class Sentence:
    id: str
    text: str
    cites: tuple[Cite, ...]
    #: The label when written. The label shown is worked out again at each read (Checker.basis).
    basis: str

    def row(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "cites": [c.row() for c in self.cites], "basis": self.basis}

    @staticmethod
    def from_row(row: Any) -> Sentence | None:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            return None
        cites = cites_from_rows(row.get("cites"))
        if not cites:
            return None
        return Sentence(str(row.get("id") or new_id("sen")), row["text"], cites, str(row.get("basis") or CONFIRMED))


@dataclass(frozen=True)
class Proposal:
    """Sai's new text for a section the person wrote. Accepting it keeps the section the person's."""

    heading: str
    text: str
    #: The text and the content of its inputs; a dismissed proposal comes back only when one of them changes.
    key: str
    from_version: int
    #: What it rests on. A proposal is shown only while every cite still stands; a row with none never is.
    cites: tuple[Cite, ...] = ()

    def row(self) -> dict[str, Any]:
        return {"heading": self.heading, "text": self.text, "key": self.key, "from_version": self.from_version,
                "cites": [c.row() for c in self.cites]}

    @staticmethod
    def from_row(row: Any) -> Proposal | None:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            return None
        return Proposal(str(row.get("heading") or ""), row["text"], str(row.get("key") or ""),
                        int(row.get("from_version") or 0), cites_from_rows(row.get("cites")))


@dataclass(frozen=True)
class Section:
    id: str
    heading: str
    author: str
    #: Goes up whenever the heading or the body changes; an edit from an older rev is refused.
    rev: int = 1
    sentences: tuple[Sentence, ...] = ()
    text: str = ""
    proposal: Proposal | None = None
    dismissed_key: str | None = None

    def row(self) -> dict[str, Any]:
        return {"id": self.id, "heading": self.heading, "author": self.author, "rev": self.rev,
                "sentences": [s.row() for s in self.sentences], "text": self.text,
                "proposal": self.proposal.row() if self.proposal else None, "dismissed_key": self.dismissed_key}

    @staticmethod
    def from_row(row: Any) -> Section | None:
        if not isinstance(row, dict) or not row.get("id"):
            return None
        author = AUTHOR_USER if row.get("author") == AUTHOR_USER else AUTHOR_SAI
        return Section(
            id=str(row["id"]), heading=str(row.get("heading") or ""), author=author, rev=int(row.get("rev") or 1),
            sentences=tuple(s for s in (Sentence.from_row(r) for r in row.get("sentences") or []) if s is not None),
            text=str(row.get("text") or ""), proposal=Proposal.from_row(row.get("proposal")),
            dismissed_key=row.get("dismissed_key") or None)


@dataclass(frozen=True)
class Cursor:
    """The last of the person's messages Sai has read: its time, and every id read at that time. What came after it is
    read from the order of the messages; the time counts only when none of the ids is stored any more."""

    at: str
    ids_at: tuple[str, ...]

    def pending(self, messages: list[Any], order: list[str]) -> list[Any]:
        """The messages after this one. `order` has the id of every stored message, those of deleted chats too."""
        place = {id_: n for n, id_ in enumerate(order)}
        read = [place[i] for i in self.ids_at if i in place]
        if read:
            return [m for m in messages if place.get(m.id, -1) > max(read)]
        return [m for m in messages if m.created_at >= self.at]

    def row(self) -> dict[str, Any]:
        return {"at": self.at, "ids_at": list(self.ids_at)}

    @staticmethod
    def from_row(row: Any) -> Cursor | None:
        if not isinstance(row, dict) or not row.get("at"):
            return None
        return Cursor(str(row["at"]), tuple(str(i) for i in row.get("ids_at") or []))


@dataclass(frozen=True)
class PortraitVersion:
    tenant_id: str
    version: int
    kind: str
    locale: str
    title: str
    sections: tuple[Section, ...]
    cursor: Cursor | None
    input_digest: str
    base_version: int | None = None
    id: str = field(default_factory=lambda: new_id("por", 12))
    created_at: str = field(default_factory=utcnow)
    run: dict[str, Any] | None = None
    schema_version: int = SCHEMA_VERSION

    def row(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "id": self.id, "tenant_id": self.tenant_id,
                "version": self.version, "base_version": self.base_version, "kind": self.kind,
                "locale": self.locale, "title": self.title, "sections": [s.row() for s in self.sections],
                "cursor": self.cursor.row() if self.cursor else None, "input_digest": self.input_digest,
                "created_at": self.created_at, "run": self.run}

    @staticmethod
    def from_row(row: Any) -> PortraitVersion | None:
        if not isinstance(row, dict) or not row.get("id") or not row.get("tenant_id"):
            return None
        try:
            return PortraitVersion(
                tenant_id=str(row["tenant_id"]), version=int(row.get("version") or 1), kind=str(row.get("kind") or ""),
                locale=locale_of(row.get("locale")), title=str(row.get("title") or ""),
                sections=tuple(s for s in (Section.from_row(r) for r in row.get("sections") or []) if s is not None),
                cursor=Cursor.from_row(row.get("cursor")), input_digest=str(row.get("input_digest") or ""),
                base_version=row.get("base_version"), id=str(row["id"]), created_at=str(row.get("created_at") or ""),
                run=row.get("run") if isinstance(row.get("run"), dict) else None,
                schema_version=int(row.get("schema_version") or 1))
        except (TypeError, ValueError):
            return None

    def section(self, section_id: str) -> Section | None:
        return next((s for s in self.sections if s.id == section_id), None)

    def follow(self, kind: str, sections: tuple[Section, ...]) -> PortraitVersion:
        """The next version after a change by the person: everything else is copied."""
        return replace(self, version=self.version + 1, base_version=self.version, kind=kind, sections=sections,
                       id=new_id("por", 12), created_at=utcnow(), run=None)


@dataclass(frozen=True)
class PortraitRun:
    tenant_id: str
    trigger: str
    outcome: str
    input_digest: str
    version_id: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    dropped_sentences: int = 0
    route: str = ""
    error: str | None = None
    at: str = field(default_factory=utcnow)
    schema_version: int = SCHEMA_VERSION

    def row(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_row(row: Any) -> PortraitRun | None:
        if not isinstance(row, dict) or not row.get("outcome") or not row.get("tenant_id"):
            return None
        known = {f for f in PortraitRun.__dataclass_fields__}
        try:
            return PortraitRun(**{k: v for k, v in row.items() if k in known})
        except TypeError:
            return None

    def view(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("at", "trigger", "outcome", "tokens_in", "tokens_out",
                                              "dropped_sentences", "route", "error")}


class PortraitError(Exception):
    def __init__(self, status: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status, self.code, self.extra = status, code, extra

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, **self.extra}
