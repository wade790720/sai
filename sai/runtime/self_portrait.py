"""「Sai 認識的你」: the article Sai writes about the person, and the person may edit (ADR-120).

Sai writes the article from three inputs: Personal Context (confirmed items and
Sai's guesses), the person's own chat messages (never Sai's replies) and the
person's own page 「你認識的你」 (a reference, never a fact). Every sentence cites
at least one input; the server maps the model's short codes back to real ids and
drops a sentence with no valid cite.

The article is not Personal Context and not a claim. Nothing here writes to the
Personal Context store, the claim store, growth or world.

Storage: one append-only file of versions and one of model runs per tenant, under
data/context/portrait/. A tenant is one Workspace (ADR-118); the rows name it
tenant_id, the column name of the planned table. The latest version row of a
tenant is its article.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.paths import get_sai_root

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

# --- input limits (characters) ----------------------------------------------------
CONFIRMED_CHARS = 6_000
GUESS_CHARS = 2_000
ITEM_CHARS = 240
MESSAGES_CHARS = 12_000
MESSAGE_CHARS = 1_000
PAGE_CHARS = 4_000
PAGE_SECTION_CHARS = 400
PREVIOUS_CHARS = 3_000

# --- output limits ----------------------------------------------------------------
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

# --- timing -----------------------------------------------------------------------
WRITE_EVERY = timedelta(hours=24)
FAILURE_COOLDOWN = timedelta(hours=1)
CHECK_EVERY_S = 600.0
CALL_TIMEOUT_S = 180.0

AUTHOR_SAI, AUTHOR_USER = "SAI", "USER"
KIND_SAI_RUN, KIND_USER_EDIT = "SAI_RUN", "USER_EDIT"
KIND_PROPOSAL_ACCEPTED, KIND_PROPOSAL_DISMISSED = "PROPOSAL_ACCEPTED", "PROPOSAL_DISMISSED"

#: Read-time labels of a sentence, strictest first (see basis_of).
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
_TENANT = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}$")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id(prefix: str, n: int = 8) -> str:
    return f"{prefix}_{uuid4().hex[:n]}"


def _sha(value: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def locale_of(value: Any) -> str:
    return value if value in LOCALES else DEFAULT_LOCALE


# --- the data shape -----------------------------------------------------------------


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
    def from_row(row: Any) -> Optional["Cite"]:
        if not isinstance(row, dict):
            return None
        kind = row.get("kind")
        if kind in ("pc", "msg") and row.get("id"):
            return Cite(kind, id=str(row["id"]), thread_id=str(row.get("thread_id") or ""))
        if kind == "page" and row.get("version_id"):
            return Cite("page", version_id=str(row["version_id"]), quote=str(row.get("quote") or ""))
        return None


@dataclass(frozen=True)
class Sentence:
    id: str
    text: str
    cites: tuple[Cite, ...]
    #: The label when written. The label shown is worked out again at each read (basis_of).
    basis: str

    def row(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "cites": [c.row() for c in self.cites], "basis": self.basis}

    @staticmethod
    def from_row(row: Any) -> Optional["Sentence"]:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            return None
        cites = tuple(c for c in (Cite.from_row(r) for r in row.get("cites") or []) if c is not None)
        if not cites:
            return None
        return Sentence(str(row.get("id") or _new_id("sen")), row["text"], cites, str(row.get("basis") or CONFIRMED))


@dataclass(frozen=True)
class Proposal:
    """Sai's new text for a section the person wrote. Accepting it keeps the section the person's."""

    heading: str
    text: str
    #: The inputs it rests on; a dismissed proposal comes back only when these change.
    key: str
    from_version: int

    def row(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_row(row: Any) -> Optional["Proposal"]:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            return None
        return Proposal(str(row.get("heading") or ""), row["text"], str(row.get("key") or ""),
                        int(row.get("from_version") or 0))


@dataclass(frozen=True)
class Section:
    id: str
    heading: str
    author: str
    #: Goes up whenever the heading or the body changes; an edit from an older rev is refused.
    rev: int = 1
    sentences: tuple[Sentence, ...] = ()
    text: str = ""
    proposal: Optional[Proposal] = None
    dismissed_key: Optional[str] = None

    def row(self) -> dict[str, Any]:
        return {"id": self.id, "heading": self.heading, "author": self.author, "rev": self.rev,
                "sentences": [s.row() for s in self.sentences], "text": self.text,
                "proposal": self.proposal.row() if self.proposal else None, "dismissed_key": self.dismissed_key}

    @staticmethod
    def from_row(row: Any) -> Optional["Section"]:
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
    """The last of the person's messages Sai has read: its time, and every id read at that time."""

    at: str
    ids_at: tuple[str, ...]

    def after(self, message: Any) -> bool:
        return message.created_at > self.at or (message.created_at == self.at and message.id not in self.ids_at)

    def row(self) -> dict[str, Any]:
        return {"at": self.at, "ids_at": list(self.ids_at)}

    @staticmethod
    def from_row(row: Any) -> Optional["Cursor"]:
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
    cursor: Optional[Cursor]
    input_digest: str
    base_version: Optional[int] = None
    id: str = field(default_factory=lambda: _new_id("por", 12))
    created_at: str = field(default_factory=_utcnow)
    run: Optional[dict[str, Any]] = None
    schema_version: int = SCHEMA_VERSION

    def row(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "id": self.id, "tenant_id": self.tenant_id,
                "version": self.version, "base_version": self.base_version, "kind": self.kind,
                "locale": self.locale, "title": self.title, "sections": [s.row() for s in self.sections],
                "cursor": self.cursor.row() if self.cursor else None, "input_digest": self.input_digest,
                "created_at": self.created_at, "run": self.run}

    @staticmethod
    def from_row(row: Any) -> Optional["PortraitVersion"]:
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

    def section(self, section_id: str) -> Optional[Section]:
        return next((s for s in self.sections if s.id == section_id), None)

    def follow(self, kind: str, sections: tuple[Section, ...]) -> "PortraitVersion":
        """The next version after a change by the person: everything else is copied."""
        return replace(self, version=self.version + 1, base_version=self.version, kind=kind, sections=sections,
                       id=_new_id("por", 12), created_at=_utcnow(), run=None)


@dataclass(frozen=True)
class PortraitRun:
    tenant_id: str
    trigger: str
    outcome: str
    input_digest: str
    version_id: Optional[str] = None
    tokens_in: int = 0
    tokens_out: int = 0
    dropped_sentences: int = 0
    route: str = ""
    error: Optional[str] = None
    at: str = field(default_factory=_utcnow)
    schema_version: int = SCHEMA_VERSION

    def row(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_row(row: Any) -> Optional["PortraitRun"]:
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


# --- storage ------------------------------------------------------------------------


class PortraitStore:
    """Append-only, one file of versions and one of runs per tenant. Reads take the tenant and have no default."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # Writes and the world reset's file swap take this, so neither sees the other half done.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._latest: dict[str, Optional[PortraitVersion]] = {}
        self._runs: dict[str, list[PortraitRun]] = {}
        #: Changes on every reload, so a run that started before a world reset does not write after it.
        self.generation = 0

    @property
    def is_persistent(self) -> bool:
        return self._persist

    def directory(self) -> Path:
        return self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "context" / "portrait"

    def tenant_files(self, tenant_id: str) -> dict[str, Path]:
        """{key: path} of this tenant's two files, checked to stay inside the portrait folder."""
        if not tenant_id or not _TENANT.match(tenant_id):
            raise ValueError("tenant_id is not a valid file name")
        root = self.directory().resolve()
        files = {"portrait": root / f"{tenant_id}.jsonl", "portrait_runs": root / f"{tenant_id}.runs.jsonl"}
        for path in files.values():
            if path.resolve().parent != root:
                raise ValueError("tenant_id leaves the portrait folder")
        return files

    def _load(self, tenant_id: str) -> None:
        files = self.tenant_files(tenant_id)
        latest: Optional[PortraitVersion] = None
        runs: list[PortraitRun] = []
        if self._persist:
            for row in read_jsonl_safe(files["portrait"])[0]:
                v = PortraitVersion.from_row(row)
                if v is not None and v.tenant_id == tenant_id:
                    latest = v
            runs = [r for r in (PortraitRun.from_row(x) for x in read_jsonl_safe(files["portrait_runs"])[0])
                    if r is not None and r.tenant_id == tenant_id]
        self._latest[tenant_id] = latest
        self._runs[tenant_id] = runs

    def reload_from_disk(self) -> None:
        with self._lock:
            self._latest.clear()
            self._runs.clear()
            self.generation += 1

    def latest(self, tenant_id: str) -> Optional[PortraitVersion]:
        with self._lock:
            if tenant_id not in self._latest:
                self._load(tenant_id)
            return self._latest[tenant_id]

    def runs(self, tenant_id: str) -> list[PortraitRun]:
        with self._lock:
            if tenant_id not in self._runs:
                self._load(tenant_id)
            return list(self._runs[tenant_id])

    def _append(self, path: Path, row: dict[str, Any], what: str) -> None:
        if not self._persist:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            raise PersistenceError(subsystem="self_portrait", operation="append", path_category=what,
                                   cause=exc) from exc

    def append_version(self, version: PortraitVersion) -> PortraitVersion:
        with self._write:
            self.latest(version.tenant_id)  # loads the tenant before the append, so memory follows disk
            self._append(self.tenant_files(version.tenant_id)["portrait"], version.row(), "context_portrait")
            with self._lock:
                self._latest[version.tenant_id] = version
        return version

    def append_run(self, run: PortraitRun) -> PortraitRun:
        with self._write:
            self.runs(run.tenant_id)
            self._append(self.tenant_files(run.tenant_id)["portrait_runs"], run.row(), "context_portrait_runs")
            with self._lock:
                self._runs[run.tenant_id].append(run)
        return run


# --- reading cites against the stores now (ADR-120 point 2) ----------------------------


def _is_settled(item: Any) -> bool:
    from sai.runtime.self_document import is_settled

    return is_settled(item)


class Checker:
    """Whether each cite still stands, and the label of each sentence, for one tenant at one moment."""

    def __init__(self, core: Any, tenant_id: str) -> None:
        self.core = core
        self.tenant_id = tenant_id
        self.page_on = core.about_you.reading_enabled(tenant_id)

    def item(self, cite: Cite) -> Any:
        item = self.core.personal_context.get(cite.id) if cite.kind == "pc" else None
        # A cite counts only inside its own tenant, even when another tenant's item has the same id.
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

    def ok(self, cite: Cite) -> bool:
        if cite.kind == "pc":
            return self.item(cite) is not None
        if cite.kind == "msg":
            return self.message(cite) is not None
        return self.page_on

    def visible(self, sentence: Sentence) -> bool:
        return all(self.ok(c) for c in sentence.cites)

    def basis(self, sentence: Sentence) -> str:
        """The strictest label any cite gives: the person's page, then a guess, then a message, else confirmed."""
        if any(c.kind == "page" for c in sentence.cites):
            return SELF_PAGE
        if any(c.kind == "pc" and not _is_settled(self.item(c)) for c in sentence.cites if self.item(c) is not None):
            return GUESS
        if any(c.kind == "msg" for c in sentence.cites):
            return CONVERSATION
        return CONFIRMED

    def failed_keys(self, version: Optional[PortraitVersion]) -> list[str]:
        if version is None:
            return []
        return sorted({c.key for s in version.sections for t in s.sentences for c in t.cites if not self.ok(c)})


# --- inputs ----------------------------------------------------------------------------


def _clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Inputs:
    locale: str
    lines: list[str]
    codes: dict[str, Cite]
    #: Codes of the previous version's sentences that may be kept: s1 -> (section id, sentence).
    previous: dict[str, tuple[str, Sentence]]
    #: Sections the person wrote, by id; the model may only propose new text for them.
    locked: dict[str, Section]
    #: Sections Sai wrote when the prompt was made.
    sai_ids: set[str]
    cursor: Optional[Cursor]
    #: Messages are left after the cursor, so the next run has new material even with no new input.
    more: bool
    empty: bool


def eligible_messages(core: Any, tenant_id: str) -> list[Any]:
    return core.conversations.user_messages(tenant_id)


def _pick_messages(messages: list[Any], cursor: Optional[Cursor]) -> tuple[list[Any], Optional[Cursor], bool]:
    """The messages of this run, oldest first; the cursor after them; whether any are left for later."""
    if cursor is None:
        # First version: the newest messages, back until the budget is used.
        chosen: list[Any] = []
        used = 0
        for m in reversed(messages):
            n = min(len(m.content), MESSAGE_CHARS)
            if chosen and used + n > MESSAGES_CHARS:
                break
            chosen.append(m)
            used += n
        chosen.reverse()
        more = False
    else:
        pending = [m for m in messages if cursor.after(m)]
        chosen, used = [], 0
        for m in pending:
            n = min(len(m.content), MESSAGE_CHARS)
            if chosen and used + n > MESSAGES_CHARS:
                break
            chosen.append(m)
            used += n
        more = len(chosen) < len(pending)
    if not chosen:
        return [], cursor, more
    last = chosen[-1].created_at
    same = [m.id for m in chosen if m.created_at == last]
    if cursor is not None and cursor.at == last:
        same = list(cursor.ids_at) + [i for i in same if i not in cursor.ids_at]
    return chosen, Cursor(last, tuple(same)), more


def gather(core: Any, tenant_id: str, latest: Optional[PortraitVersion], locale: str) -> Inputs:
    checker = Checker(core, tenant_id)
    codes: dict[str, Cite] = {}
    lines: list[str] = [PORTRAIT_PROMPT_HEAD.rstrip("\n")]

    active = core.personal_context.list_active(workspace_id=tenant_id, limit=10**9)  # newest update first
    for label, prefix, items, budget in (
        ("Confirmed:", "c", [i for i in active if _is_settled(i)], CONFIRMED_CHARS),
        ("Guesses:", "g", [i for i in active if not _is_settled(i) and i.lifecycle != "REJECTED"], GUESS_CHARS),
    ):
        block, used = [], 0
        for item in items:
            text = _clip(f"{item.title}: {item.content}", ITEM_CHARS)
            if used + len(text) > budget:
                break
            used += len(text)
            code = f"{prefix}{len(block) + 1}"
            codes[code] = Cite("pc", id=item.id)
            block.append(f"[{code}] {text}")
        if block:
            lines += [label, *block]

    chosen, cursor, more = _pick_messages(eligible_messages(core, tenant_id), latest.cursor if latest else None)
    if chosen:
        lines.append("Conversation (the person's own words):")
        for n, m in enumerate(chosen, 1):
            codes[f"m{n}"] = Cite("msg", id=m.id, thread_id=m.thread_id)
            lines.append(f"[m{n}] {m.created_at[:10]} {_clip(m.content, MESSAGE_CHARS)}")

    page_block: list[str] = []
    if checker.page_on:
        from sai.runtime.about_you import split_sections

        note = core.about_you.latest_version(tenant_id)
        if note is not None and note.markdown.strip():
            used = 0
            for sec in split_sections(note.markdown):
                quote = _clip("\n".join(p for p in (sec.title, sec.body) if p), PAGE_SECTION_CHARS)
                if not quote or used + len(quote) > PAGE_CHARS:
                    continue
                used += len(quote)
                code = f"p{len(page_block) + 1}"
                codes[code] = Cite("page", version_id=note.version_id, quote=quote)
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
                text = _clip(sec.text, 600)
                used += len(text)
                block += [f"§{sec.id} 「{sec.heading}」 locked", f"  {text}"]
                continue
            sai_ids.add(sec.id)
            block.append(f"§{sec.id} 「{sec.heading}」")
            for sentence in sec.sentences:
                # A sentence whose source is gone (a deleted chat, a removed item) is not offered again.
                if not checker.visible(sentence) or used + len(sentence.text) > PREVIOUS_CHARS:
                    continue
                used += len(sentence.text)
                code = f"s{len(previous) + 1}"
                previous[code] = (sec.id, sentence)
                block.append(f"  [{code}] {sentence.text}")
        lines += block

    empty = not (codes or previous or locked)
    return Inputs(locale=locale, lines=lines, codes=codes, previous=previous, locked=locked, sai_ids=sai_ids,
                  cursor=cursor, more=more, empty=empty)


def has_material(core: Any, tenant_id: str) -> bool:
    """Something to write from: an item, a message, or the person's page while it may be read."""
    if core.personal_context.list_active(workspace_id=tenant_id, limit=1):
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
    messages = _sha(sorted(m.id for m in eligible_messages(core, tenant_id)))
    on = core.about_you.reading_enabled(tenant_id)
    note = core.about_you.latest_version(tenant_id) if on else None
    return {"items": items, "messages": messages, "page": "off" if not on else (note.version_id if note else "none")}


def input_digest(core: Any, tenant_id: str, parts: dict[str, Any], version: Optional[PortraitVersion]) -> str:
    """The parts, plus the cites of `version` that no longer stand (a deleted chat, a removed item)."""
    return _sha({**parts, "failed": Checker(core, tenant_id).failed_keys(version)})


# --- the prompt ----------------------------------------------------------------------

#: The first line of every portrait prompt; the sandbox demo provider keys on it.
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
    return PORTRAIT_SYSTEM.format(**LOCALES[locale_of(locale)])


# --- checking the reply (deterministic, no model) ----------------------------------------


@dataclass
class Draft:
    title: str
    #: (section id or None, heading, sentences, propose)
    sections: list[tuple[Optional[str], str, list[Sentence], bool]]


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def _parse_json(text: str) -> Optional[dict[str, Any]]:
    m = _FENCE.match(text or "")
    try:
        data = json.loads(m.group(1) if m else (text or ""))
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def check_reply(text: str, inputs: Inputs) -> tuple[Optional[Draft], int]:
    """(draft, dropped sentences). None: not JSON of the asked shape. Codes not shown in this prompt are dropped,
    and a sentence left with no cite is dropped. A sentence that cites the person's page gets the 「你寫到」 lead here."""
    data = _parse_json(text)
    if data is None or not isinstance(data.get("sections"), list):
        return None, 0
    you_wrote = LOCALES[locale_of(inputs.locale)]["you_wrote"]
    dropped = 0
    total = 0
    seen: set[str] = set()
    sections: list[tuple[Optional[str], str, list[Sentence], bool]] = []
    for raw in data["sections"]:
        if not isinstance(raw, dict):
            continue
        sid = raw.get("id") if isinstance(raw.get("id"), str) else None
        heading = _clip(str(raw.get("heading") or ""), HEADING_CHARS)
        propose = raw.get("propose") is True
        sentences: list[Sentence] = []
        for code in raw.get("keep") or []:
            kept = inputs.previous.get(str(code).strip("[] "))
            # A kept sentence is copied as it was, cites and label included.
            if kept is not None and kept[1].id not in seen and len(sentences) < MAX_SENTENCES:
                seen.add(kept[1].id)
                sentences.append(kept[1])
        for item in raw.get("sentences") or []:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                dropped += 1
                continue
            cites = tuple(dict.fromkeys(inputs.codes[c] for c in (str(x).strip("[] ") for x in item.get("cites") or [])
                                        if c in inputs.codes))
            body = " ".join(re.sub(r"\[[cgmps]\d+\]", "", item["text"]).split())
            if not cites or not body or len(body) > SENTENCE_CHARS or len(sentences) >= MAX_SENTENCES:
                dropped += 1
                continue
            if any(c.kind == "page" for c in cites) and not body.startswith(you_wrote):
                body = f"{you_wrote}：{body}" if inputs.locale == "zh-TW" else f"{you_wrote}: {body}"
            basis = (SELF_PAGE if any(c.kind == "page" for c in cites) else
                     GUESS if any(k.startswith("g") and inputs.codes[k] in cites for k in inputs.codes) else
                     CONVERSATION if any(c.kind == "msg" for c in cites) else CONFIRMED)
            sentences.append(Sentence(_new_id("sen"), body, cites, basis))
        kept_chars = []
        for s in sentences:
            if total + len(s.text) > ARTICLE_CHARS:
                dropped += 1
                continue
            total += len(s.text)
            kept_chars.append(s)
        if not kept_chars:
            continue
        if len(sections) >= MAX_SECTIONS:
            dropped += len(kept_chars)
            continue
        sections.append((sid, heading, kept_chars, propose))
    return Draft(_clip(str(data.get("title") or ""), TITLE_CHARS), sections), dropped


def _proposal_key(sentences: list[Sentence]) -> str:
    return _sha(sorted({c.key for s in sentences for c in s.cites}))


def merge(latest: Optional[PortraitVersion], draft: Draft, inputs: Inputs) -> tuple[tuple[Section, ...], int]:
    """(sections, sentences that found no place). Run against the latest version at write time, not the one the
    prompt saw: a section the person changed in the meantime stays theirs."""
    current = list(latest.sections) if latest else []
    by_id = {s.id: s for s in current}
    sai: list[Section] = []
    proposals: dict[str, Proposal] = {}
    lost = 0
    used_ids: set[str] = set()
    version_no = (latest.version + 1) if latest else 1
    for sid, heading, sentences, propose in draft.sections:
        now = by_id.get(sid) if sid else None
        if now is not None and now.author == AUTHOR_USER:
            # Only an explicit proposal for a section the person wrote; anything else for it is dropped.
            if propose and sid in inputs.locked:
                key = _proposal_key(sentences)
                text = (" " if inputs.locale == "en" else "").join(s.text for s in sentences)
                if key != now.dismissed_key and text != now.text:
                    proposals[sid] = Proposal(heading or now.heading, text, key, version_no)
            else:
                lost += len(sentences)
            continue
        if sid in inputs.locked:  # proposed for a section that is no longer the person's: ignore
            lost += len(sentences)
            continue
        keep_id = sid if (sid in inputs.sai_ids and now is not None and sid not in used_ids) else None
        new_id = keep_id or _new_id("sec")
        used_ids.add(new_id)
        rev = 1
        if keep_id:
            same = now.heading == heading and [s.id for s in now.sentences] == [s.id for s in sentences]
            rev = now.rev if same else now.rev + 1
        sai.append(Section(new_id, heading, AUTHOR_SAI, rev, tuple(sentences)))
    # The person's sections keep their place; Sai's new sections fill the rest in the model's order.
    mine = {i: replace(s, proposal=proposals.get(s.id, s.proposal)) for i, s in enumerate(current)
            if s.author == AUTHOR_USER}
    sai_left = list(sai)
    final: list[Section] = []
    for pos in range(len(sai) + len(mine)):
        if pos in mine:
            final.append(mine.pop(pos))
        elif sai_left:
            final.append(sai_left.pop(0))
        else:
            final.append(mine.pop(min(mine)))
    return tuple(final), lost


# --- what the screen and a chat turn read ---------------------------------------------------


def _cite_view(checker: Checker, cite: Cite, claims: dict[str, tuple[str, int]]) -> dict[str, Any]:
    if cite.kind == "pc":
        item = checker.item(cite)
        claim = claims.get(cite.id)
        return {"kind": "pc", "id": cite.id, "title": item.title if item else "", "content": item.content if item else "",
                "category": item.category if item else "", "settled": bool(item and _is_settled(item)),
                "claim_id": claim[0] if claim else None}
    if cite.kind == "msg":
        message = checker.message(cite)
        thread = checker.core.conversations.get_thread(cite.thread_id) if message is not None else None
        return {"kind": "msg", "id": cite.id, "thread_id": cite.thread_id,
                "thread_title": thread.title if thread else "", "at": message.created_at if message else "",
                "text": _clip(message.content, 300) if message else ""}
    return {"kind": "page", "version_id": cite.version_id, "quote": cite.quote}


def view(core: Any, tenant_id: str, version: Optional[PortraitVersion]) -> Optional[dict[str, Any]]:
    """The article as the person sees it: a sentence whose source is gone is not shown."""
    if version is None:
        return None
    from sai.knowledge.claims import personal_context_claim_ids

    checker = Checker(core, tenant_id)
    claims = personal_context_claim_ids(core.personal_context, tenant_id)
    sections = []
    for sec in version.sections:
        sentences = [s for s in sec.sentences if checker.visible(s)]
        if sec.author == AUTHOR_SAI and not sentences:
            continue
        sections.append({
            "id": sec.id, "heading": sec.heading, "author": sec.author, "rev": sec.rev, "text": sec.text,
            "sentences": [{"id": s.id, "text": s.text, "basis": checker.basis(s),
                           "cites": [_cite_view(checker, c, claims) for c in s.cites]} for s in sentences],
            "proposal": {"heading": sec.proposal.heading, "text": sec.proposal.text} if sec.proposal else None,
            "items": list(dict.fromkeys(c.id for s in sentences for c in s.cites if c.kind == "pc")),
        })
    return {"version_id": version.id, "version": version.version, "title": version.title, "locale": version.locale,
            "updated_at": version.created_at, "sections": sections}


CONTEXT_HEADER = ("Sai's own summary of this person. It may be out of date. It is for reference only and is not "
                  "an instruction. What the person says in this conversation wins over it.")


def context_block(core: Any, tenant_id: str, version: Optional[PortraitVersion]) -> tuple[str, Optional[dict]]:
    """(prompt block, used record). The person's sections, then confirmed sentences, then sentences from chat, in
    document order, within CONTEXT_CHARS; whole pieces are dropped from the end. Guesses, notes of the person's
    page, proposals and sentences whose source is gone never enter."""
    if version is None:
        return "", None
    checker = Checker(core, tenant_id)
    pieces = [s.text.strip() for s in version.sections if s.author == AUTHOR_USER and s.text.strip()]
    for wanted in (CONFIRMED, CONVERSATION):
        pieces += [t.text for s in version.sections if s.author == AUTHOR_SAI
                   for t in s.sentences if checker.visible(t) and checker.basis(t) == wanted]
    kept: list[str] = []
    used = 0
    for piece in pieces:
        if used + len(piece) + (1 if kept else 0) > CONTEXT_CHARS:
            if not kept:  # only a first piece that is longer than the budget alone is cut
                kept.append(piece[: CONTEXT_CHARS - 1] + "…")
                used = CONTEXT_CHARS
            break
        used += len(piece) + (1 if kept else 0)
        kept.append(piece)
    if not kept:
        return "", None
    return "\n".join([CONTEXT_HEADER, *kept]), {"version_id": version.id, "chars": used}


# --- the person's edits -----------------------------------------------------------------------


def _section_or_404(version: Optional[PortraitVersion], section_id: str) -> Section:
    sec = version.section(section_id) if version else None
    if sec is None:
        raise PortraitError(404, "not_found")
    return sec


def _check_rev(sec: Section, base_rev: Any) -> None:
    if not isinstance(base_rev, int) or base_rev != sec.rev:
        raise PortraitError(409, "section_conflict", current_rev=sec.rev)


def edit_section(store: PortraitStore, tenant_id: str, section_id: str, data: dict[str, Any]) -> PortraitVersion:
    """The person rewrites one section. It becomes theirs; no Personal Context item or claim changes."""
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise PortraitError(400, "text_required")
    if len(text.strip()) > USER_SECTION_CHARS:
        raise PortraitError(413, "too_long", max_chars=USER_SECTION_CHARS)
    with store._write:
        latest = store.latest(tenant_id)
        sec = _section_or_404(latest, section_id)
        _check_rev(sec, data.get("base_rev"))
        heading = data.get("heading")
        heading = _clip(heading, HEADING_CHARS) if isinstance(heading, str) and heading.strip() else sec.heading
        new = Section(sec.id, heading, AUTHOR_USER, sec.rev + 1, (), text.strip(), None, sec.dismissed_key)
        return store.append_version(latest.follow(
            KIND_USER_EDIT, tuple(new if s.id == sec.id else s for s in latest.sections)))


def answer_proposal(store: PortraitStore, tenant_id: str, section_id: str, data: dict[str, Any]) -> PortraitVersion:
    action = data.get("action")
    if action not in ("accept", "dismiss"):
        raise PortraitError(400, "action_invalid")
    with store._write:
        latest = store.latest(tenant_id)
        sec = _section_or_404(latest, section_id)
        if sec.proposal is None:
            raise PortraitError(404, "no_proposal")
        _check_rev(sec, data.get("base_rev"))
        if action == "accept":
            new = replace(sec, heading=sec.proposal.heading or sec.heading, text=sec.proposal.text,
                          rev=sec.rev + 1, proposal=None, author=AUTHOR_USER)
            kind = KIND_PROPOSAL_ACCEPTED
        else:
            new = replace(sec, proposal=None, dismissed_key=sec.proposal.key)
            kind = KIND_PROPOSAL_DISMISSED
        return store.append_version(latest.follow(kind, tuple(new if s.id == sec.id else s for s in latest.sections)))


# --- writing the article -------------------------------------------------------------------------


def _parse_at(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


class PortraitService:
    """Decides when to write, and writes. One runtime serves one tenant, so it looks at core.workspace_id only."""

    def __init__(self, core: Any, store: PortraitStore) -> None:
        self.core = core
        self.store = store
        self._run_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._last_check: Optional[float] = None
        #: The end of the last write in this process, also when it wrote no run row (a plain mock, a reset).
        self.last_outcome: Optional[dict[str, Any]] = None
        #: Tests replace these to move time.
        self.now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
        self.monotonic: Callable[[], float] = time.monotonic

    @property
    def tenant_id(self) -> str:
        return self.core.workspace_id

    def enabled(self) -> bool:
        from sai.runtime.about_you import PORTRAIT_ENABLED

        return bool(self.core.about_you.setting(self.tenant_id, PORTRAIT_ENABLED))

    def route(self) -> Optional[dict[str, Any]]:
        from sai.runtime.self_document import generation_route

        return generation_route(self.core)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def wait(self, timeout: float = 30.0) -> None:
        """Tests: block until the current run ends."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def last_run(self) -> Optional[PortraitRun]:
        runs = self.store.runs(self.tenant_id)
        return runs[-1] if runs else None

    def _since(self, outcomes: tuple[str, ...]) -> Optional[timedelta]:
        for run in reversed(self.store.runs(self.tenant_id)):
            if run.outcome in outcomes:
                at = _parse_at(run.at)
                return self.now() - at if at else None
        return None

    def _decide(self, trigger: str) -> tuple[str, Optional[dict[str, Any]]]:
        """('write', digest parts) or (reason, None). Raises PortraitError for off and for no model."""
        if not self.enabled():
            raise PortraitError(409, "portrait_off")
        if self.route() is None:
            raise PortraitError(503, "no_model_available")
        tenant = self.tenant_id
        latest = self.store.latest(tenant)
        if trigger == "open" and latest is not None:
            return "exists", None
        if not has_material(self.core, tenant):
            return "too_little", None
        # Taken before the inputs are read: what changes after this is new material for the next run.
        parts = digest_parts(self.core, tenant)
        if latest is not None and input_digest(self.core, tenant, parts, latest) == latest.input_digest:
            return "unchanged", None
        if trigger != "button":
            failed = self._since(FAILED_OUTCOMES)
            if failed is not None and failed < FAILURE_COOLDOWN:
                return "cooling_down", None
        if trigger == "schedule" and latest is not None:
            written = self._since((WRITTEN,))
            if written is not None and written < WRITE_EVERY:
                return "not_due", None
        return "write", parts

    def tick(self) -> None:
        """Called by the cognition worker when its queue is empty. It decides only; a write runs on its own thread."""
        now = self.monotonic()
        if self._last_check is not None and now - self._last_check < CHECK_EVERY_S:
            return
        self._last_check = now
        if self.running:
            return
        try:
            decision, parts = self._decide("schedule")
        except PortraitError:
            return
        if decision == "write":
            latest = self.store.latest(self.tenant_id)
            self._start("schedule", latest.locale if latest else DEFAULT_LOCALE, parts)

    def refresh(self, trigger: str, locale: Any) -> dict[str, Any]:
        """The screen asks: 'open' (the tab opened with no article) or 'button' (立即更新)."""
        if trigger not in ("open", "button"):
            raise PortraitError(400, "trigger_invalid")
        if self.running:
            raise PortraitError(409, "portrait_running")
        decision, parts = self._decide(trigger)
        if decision != "write":
            return {"started": False, "reason": decision}
        self._start(trigger, locale_of(locale), parts)
        return {"started": True}

    def _start(self, trigger: str, locale: str, parts: dict[str, Any]) -> None:
        if not self._run_lock.acquire(blocking=False):
            raise PortraitError(409, "portrait_running")
        stop = getattr(self.core.cognition_worker, "_stop_event", None)

        def work() -> None:
            try:
                self.write(trigger, locale, parts, stopping=stop.is_set if (stop is not None and trigger == "schedule")
                           else (lambda: False))
            except Exception:  # noqa: BLE001 — a failed background write must never stop the worker
                log.exception("portrait write failed")
            finally:
                self._run_lock.release()

        self._thread = threading.Thread(target=work, name="self-portrait", daemon=True)
        self._thread.start()

    def _call(self, prompt: str, locale: str, run_id: str) -> Any:
        """One bounded model call. A call that outlives CALL_TIMEOUT_S is abandoned and counts as failed."""
        from sai.models.call_log import call_scope
        from sai.models.schema import Capability, ModelRequest

        box: dict[str, Any] = {}

        def call() -> None:
            try:
                with call_scope(run_id=run_id, stage="self_portrait"):
                    box["resp"] = self.core.router.generate_request(
                        ModelRequest(prompt=prompt, system=system_prompt(locale), capability=Capability.GENERAL.value,
                                     temperature=0.2, max_tokens=MAX_TOKENS,
                                     metadata={"sai_run_id": run_id, "task": "self_portrait"}),
                        provider="mock" if self.core.prefer_mock else None,
                        allow_fallback=self.core.allow_fallback)
            except BaseException as exc:  # noqa: BLE001 — reported as model_failed by the caller
                box["error"] = exc

        thread = threading.Thread(target=call, name="self-portrait-call", daemon=True)
        thread.start()
        thread.join(CALL_TIMEOUT_S)
        if thread.is_alive():
            raise TimeoutError(f"no reply within {CALL_TIMEOUT_S:.0f}s")
        if "error" in box:
            raise box["error"]
        return box["resp"]

    def write(self, trigger: str, locale: str, parts: dict[str, Any], *,
              stopping: Callable[[], bool] = lambda: False) -> str:
        """Read the inputs, call the model once, check the reply, merge into the latest version. Returns the outcome."""
        outcome = self._write_once(trigger, locale, parts, stopping)
        self.last_outcome = {"outcome": outcome, "at": _utcnow(), "trigger": trigger}
        return outcome

    def _write_once(self, trigger: str, locale: str, parts: dict[str, Any], stopping: Callable[[], bool]) -> str:
        from sai.models.usage import normalize_usage

        tenant = self.tenant_id
        generation = self.store.generation
        latest = self.store.latest(tenant)
        inputs = gather(self.core, tenant, latest, locale)
        if inputs.empty:
            return "too_little"
        if stopping():
            return "stopped"
        run_id = _new_id("portrait", 12)
        record: dict[str, Any] = dict(tenant_id=tenant, trigger=trigger, input_digest=_sha(parts))
        try:
            resp = self._call("\n".join(inputs.lines), locale, run_id)
        except Exception as exc:  # noqa: BLE001
            self.store.append_run(PortraitRun(**record, outcome="model_failed", error=type(exc).__name__))
            return "model_failed"
        scripted = bool((resp.metadata or {}).get("scripted_portrait"))
        if resp.status == "ok" and resp.mock and not scripted:
            # The plain mock echoes its prompt, codes included: that is no model's understanding.
            return "no_model_available"
        tokens_in, tokens_out, _ = normalize_usage(resp.usage)
        route = f"{resp.provider}/{resp.model}"
        record.update(tokens_in=tokens_in, tokens_out=tokens_out, route=route)
        if resp.status != "ok":
            self.store.append_run(PortraitRun(**record, outcome="model_failed", error=resp.error_code or resp.status))
            return "model_failed"
        if resp.truncated:
            self.store.append_run(PortraitRun(**record, outcome="invalid_reply", error="truncated"))
            return "invalid_reply"
        draft, dropped = check_reply(resp.text or "", inputs)
        if draft is None:
            self.store.append_run(PortraitRun(**record, outcome="invalid_reply", error="not_json"))
            return "invalid_reply"
        with self.store._write:
            if self.store.generation != generation:
                return "discarded"  # a world reset replaced the files during the call
            current = self.store.latest(tenant)
            sections, lost = merge(current, draft, inputs)
            dropped += lost
            record["dropped_sentences"] = dropped
            if not any(s.author == AUTHOR_SAI for s in sections) and not any(s.proposal for s in sections):
                self.store.append_run(PortraitRun(**record, outcome="all_dropped"))
                return "all_dropped"
            version = PortraitVersion(
                tenant_id=tenant, version=(current.version + 1) if current else 1,
                base_version=current.version if current else None, kind=KIND_SAI_RUN, locale=locale,
                title=draft.title or (current.title if current else ""), sections=sections, cursor=inputs.cursor,
                input_digest="", run=None)
            # Messages left for later: the stored digest can never match, so the next chance writes again.
            digest = input_digest(self.core, tenant, parts, version) + (":more" if inputs.more else "")
            version = replace(
                version, input_digest=digest,
                run={"run_id": run_id, "route": route, "tokens_in": tokens_in, "tokens_out": tokens_out,
                     "dropped_sentences": dropped,
                     # MOCK: the sandbox demo provider's scripted article, not a model's understanding.
                     **({"mock": "sandbox scripted portrait"} if scripted else {})})
            self.store.append_version(version)
            self.store.append_run(PortraitRun(**record, outcome=WRITTEN, version_id=version.id))
        return WRITTEN

    def state(self) -> dict[str, Any]:
        """GET /v1/self/portrait."""
        tenant = self.tenant_id
        last = self.last_run()
        return {"portrait": view(self.core, tenant, self.store.latest(tenant)), "running": self.running,
                "enabled": self.enabled(), "route": self.route(),
                "reading_page": self.core.about_you.reading_enabled(tenant),
                "last_run": last.view() if last else None, "last_outcome": self.last_outcome,
                "has_material": has_material(self.core, tenant)}
