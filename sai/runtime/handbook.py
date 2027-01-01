"""One handbook (跨書整理, the long version) from 2 to 10 of the person's sources (ADR-135).

    sources ──► write ──► match ──► again ──► review ──► claims ──► stored version
                one call   what each    quotes    questions,   the same check
                one        passage      that      why a source as an essence
                sentence   quotes       failed    is unused

- The writing call gets one sentence and the sources. It is not asked for citations, a layout or a length: the Owner
  compared twice on 2026-12-22 and picked the one-sentence version both times. Add no writing rules here.
- What a passage quotes is worked out after the body is written (`handbook_passages`). Code looks up every quote in the
  stored text of its source, and a quote that is not there word for word as whole sentences is not kept. That a source
  holds a sentence is all this proves; whether the passage follows from it is for the reader.
- Each answer is stored before the next call. A run that stopped is started again by the person only; it uses the
  stored answers and sends what is missing. Sai never sends a request again by itself (ADR-085 point 6).
- A run keeps the provider and the reading size it began with. When either changed, the next press begins a new run,
  which uses a paid answer of the stopped one only where the request would be the same.
- Quotes, titles and copied words of a source the person deleted are not served (`_without_removed` has the limits).
  The stored row stays as it was.
- A run that lost a step or read a part of a source is PARTIAL and says why. A run without a body stores no handbook.
- A handbook is not evidence: retrieval, growth and the next handbook read the sources, never this store.
"""

from __future__ import annotations

import itertools
import json
import logging
import math
import re
import threading
from collections.abc import Callable, Iterable
from typing import Any
from uuid import uuid4

from sai.cognition.grounding import MATERIAL_BUDGET_CHARS
from sai.knowledge.auto_growth_guard import REFUSED, Stopped
from sai.knowledge.library_reorg import consented_models
from sai.knowledge.personal_only import SOURCE_PERSONAL, personal_only
from sai.knowledge.region_names import RegionNames, names_for_models, not_theirs
from sai.model_json import first_object, without_reasoning
from sai.models.egress import egress_host, host_moved, stays_here
from sai.models.provider_chain import MAY_HAVE_BEEN_SERVED, provider_chain, walk_json
from sai.models.route_health import LostCalls
from sai.models.schema import Capability, ModelRequest
from sai.models.usage import normalize_usage
from sai.runtime import essence, standing_runs, understand
from sai.runtime import handbook_store as store
from sai.runtime.fence import _MARKER, FENCE_RULE, fence
from sai.runtime.handbook_passages import (
    COPIED_WEIGHT,
    COVERS,
    STRUCTURE,
    UNCHECKED,
    clean_body,
    join,
    provenance,
    runs,
    spelled,
    split,
    weight,
)
from sai.runtime.understand import _digest, _field

PURPOSE = "library_handbook"
PIPELINE_VERSION = "handbook/1"
TASK = "library_handbook"
MIN_SOURCES, MAX_SOURCES = 2, 10
#: The share of the context window that holds source text. The rest is for the answer and what the Codex CLI adds.
WINDOW_SHARE = 2
MAX_OUTPUT_TOKENS, SMALL_OUTPUT_TOKENS = 32_000, 8_192
#: Passages of one match call, by the output limit above. 145 is the setting of the one complete real run (814 passages,
#: 6 calls). A body of more than six times this gets more in each call. Change it only after a complete run at the new value.
MANY_PASSAGES, FEW_PASSAGES, MAX_MATCH_CALLS = 145, 80, 6
MAX_EXTRA_CALLS = 2
MAX_QUESTIONS = 5
MAX_SUBJECT, MAX_ANSWER = 200, 4_000
UNUSED_CHARS = 1_200

RUNNING, INTERRUPTED, DONE, FAILED = "RUNNING", "INTERRUPTED", "DONE", "FAILED"
COMPLETE, PARTIAL = "COMPLETE", "PARTIAL"
GONE = frozenset({"region_not_found", "source_not_found"})
#: A request left and its outcome is not known, so it may be charged (the grant's guard reads the same codes as lost).
UNCERTAIN = MAY_HAVE_BEEN_SERVED | {"UNKNOWN", "no_answer"}
REMOVED = "removed"
#: The least a title must say to be looked for without quotation marks: 4 Chinese characters or 2 words. A shorter one
#: (談判, Focus) is an ordinary word too, and is looked for in quotation marks only.
MIN_TITLE_WEIGHT = 4

_log = logging.getLogger(__name__)
_LOCK = threading.Lock()
#: The jobs a thread of this process works on. A RUNNING row outside it was cut off by a restart.
_LIVE: set[str] = set()

MATCH_SYSTEM = (
    "You check where each passage of a document came from. The document was written from the SOURCES (S1, S2, ...) "
    "and from the person's own ANSWERS (A1, A2, ...), when there are any. For each passage give covers: all when the "
    "sources or answers say everything the passage says, part when they say some of it, none when the writer added it "
    "(a transition, an example, advice or a conclusion of the writer's own). For all and part give the quotes the "
    "passage rests on, at most 4, one for each point: whole sentences copied character for character, with their "
    "punctuation, from one paragraph of that source. Never shorten, join, translate or correct a quote, and never give a part of a sentence. A quote must "
    "say what the passage says; a quote on the same topic is not enough. When you are not sure, choose part or none. "
    + FENCE_RULE
    + ' Reply with JSON only, exactly this shape, one entry for every passage id: {"passages": [{"id": "p3", '
    '"covers": "all | part | none", "quotes": [{"source": "S1", "quote": "<exact words>"}]}]}'
)
REVIEW_SYSTEM = (
    "You read a document that was written from one person's own sources. Find what is missing that only this person "
    f"can add from experience: a number, a case, a decision, a condition of their own. Write at most {MAX_QUESTIONS} "
    "concrete questions, each about one named place in the document and answerable in a few sentences. Never ask for "
    "what a book or a search would answer, and never ask again what ANSWERED holds. No question is a good answer when "
    "nothing is missing. For each source in UNUSED, say in one sentence why the document does not use it, from its "
    "text. "
    + FENCE_RULE
    + ' Reply with JSON only, exactly this shape: {"questions": ["..."], "unused": [{"source": "S2", "reason": "..."}]}'
)


def writing_request(subject: str, language: str, sources: list[tuple[str, str]], answers: list[tuple[str, str]]) -> str:
    """The whole instruction is its first sentence. `sources` holds (title, text), `answers` (question, answer)."""
    if language == "en":
        what = "these sources and the person's own additions" if answers else "these sources"
        about = ", on the subject given in SUBJECT" if subject else ""
        ask = f"Turn {what} into one document that reads well{about}, written in English."
    else:
        what = "這些來源和本人的補充" if answers else "這些來源"
        about = "主題寫在 SUBJECT，" if subject else ""
        ask = f"把{what}整理成一份好讀的文件，{about}用台灣的繁體中文寫。"
    parts = [ask]
    if subject:
        parts.append(fence("SUBJECT", subject))
    parts += [fence("SOURCE", f"{title}\n\n{text}") for title, text in sources]
    parts += [fence("ADDITION", f"{question}\n{answer}") for question, answer in answers]
    return "\n\n".join(parts)


def _error(code: str, **more: Any) -> dict[str, Any]:
    return {"ok": False, "error": code, **more}


def _language(body: dict[str, Any]) -> str:
    return "en" if str(body.get("language") or "").strip() == "en" else "zh-TW"


def _target(core: Any, body: dict[str, Any]) -> dict[str, Any]:
    """{key, subject, ids, duplicates}, or an error. Source ids win over a region, as for an essence.
    An error past the first carries the key: a stored handbook stays readable when its region grew or lost a source."""
    library = core.library
    key = essence.target_key({"source_ids": body.get("source_ids"), "region_id": body.get("region_id")})
    if key is None:
        return _error("target_required")
    subject = " ".join(str(body.get("subject") or "").split())[:MAX_SUBJECT]
    named = {"key": key, "subject": subject}
    kind, _, rest = key.partition(":")
    if kind == "region":
        if rest not in library.region_index().names:
            return _error("region_not_found", **named)
        subject = named["subject"] = subject or names_for_models(library).get(rest, "")
        asked = essence.region_members(library, rest)
    else:
        raw = body["source_ids"].split(",") if isinstance(body["source_ids"], str) else body["source_ids"]
        asked = list(dict.fromkeys(str(sid or "").strip() for sid in raw if str(sid or "").strip()))
        out = library.taken_away(asked)
        missing = [sid for sid in asked if sid in out or library.head(sid) is None]
        if missing and not any(h["key"] == key for h in store.handbooks(library).values()):
            return _error("source_not_found", source_ids=missing, **named)
        # A handbook made before one of its sources was deleted can be made again from the others, under the same key.
        asked = [sid for sid in asked if sid not in missing]
    ids = library.one_per_document(asked)
    if len(ids) < MIN_SOURCES:
        return _error("too_few_sources", count=len(ids), min=MIN_SOURCES, **named)
    if len(ids) > MAX_SOURCES:
        return _error("too_many_sources", count=len(ids), max=MAX_SOURCES, **named)
    return {"ok": True, "key": key, "subject": subject, "ids": ids, "duplicates": [s for s in asked if s not in ids]}


def _room(router: Any, provider: str | None, models: list[str]) -> int:
    """Characters of source text one call carries. A chain that reports no window gets what a chat turn gets."""
    size = essence.context_window(router, provider, models)
    return size // WINDOW_SHARE if size and size >= essence.LARGE_WINDOW else MATERIAL_BUDGET_CHARS


def _read(core: Any, ids: list[str], subject: str, room: int) -> list[dict[str, Any]]:
    """Each source with its full text and the part a call carries. A short source gives its unused share to the others."""
    out: list[dict[str, Any]] = []
    for sid in ids:
        page, full = core.library.head(sid) or {}, essence._full_text(core, sid)
        text = (full or "").strip()
        out.append({"id": sid, "title": str(page.get("title") or sid), "content_hash": page.get("content_hash"),
                    "text": text, "chars_total": len(text), "readable": full is not None})  # fmt: skip
    left = room
    for n, row in enumerate(sorted(out, key=lambda r: int(r["chars_total"]))):
        row["passage"], row["shown"] = essence.select_passage(row["text"], subject, left // (len(out) - n))
        row["chars_read"] = len(row["passage"])
        left -= row["chars_read"]
    return out


def _scope(
    target: dict[str, Any], language: str, room: int, sources: list[dict[str, Any]], replies: list[dict[str, Any]]
) -> str:
    """What one run is made from, with how much of it a call carries. A consent and a restart hold only while it is
    the same."""
    parts = [PIPELINE_VERSION, target["key"], language, str(room), target["subject"]]
    parts += [f"{s['id']}={s['content_hash']}" for s in sources]
    parts += [f"{r['question_id']}={r['text']}" for r in replies]
    return str(_digest("\n".join(parts)))


def _plan(
    core: Any, route: tuple[str | None, str | None], body: dict[str, Any], models: list[str] | None = None
) -> dict[str, Any]:
    """The run a press would start. `models` are those that will answer, when they are not the provider's own chain."""
    target = _target(core, body)
    if not target["ok"]:
        return target
    provider, model = route
    router, language = core.router, _language(body)
    chain = models
    if chain is None:
        chain = provider_chain(router, provider, Capability.FAST.value) if provider else []
    room = _room(router, provider, chain)
    sources = _read(core, target["ids"], target["subject"], room)
    replies = _replies(core.library, target["key"])
    readable = sum(1 for s in sources if s["text"])
    error = "no_model" if provider is None else "too_few_sources" if readable < MIN_SOURCES else None
    return {
        "ok": error is None,
        "error": error,
        **({"count": readable, "min": MIN_SOURCES} if error == "too_few_sources" else {}),
        "purpose": PURPOSE,
        "key": target["key"],
        "subject": target["subject"],
        "language": language,
        "provider": provider,
        "model": model,
        "egress_host": egress_host(router, provider) if provider else None,
        "local": stays_here(router, provider),
        "chain": chain,
        "sources": [{k: s[k] for k in ("id", "title", "chars_total", "chars_read", "shown")} for s in sources],
        "duplicates": target["duplicates"],
        "partly_read": [s["id"] for s in sources if s["shown"] != "whole"],
        "answers": len(replies),
        "calls": 3 + MAX_MATCH_CALLS + MAX_EXTRA_CALLS + essence.call_ceiling(len(sources)),
        "scope": _scope(target, language, room, sources, replies),
        "room": room,
    }


def _offered(
    core: Any, route: tuple[str | None, str | None], body: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """(the run a press would start, the standing grant when it covers that run). The grant's provider answers then,
    which can be another than `route`. Without a grant, or while it is paused, the plan is that of `route`."""
    target = _target(core, body)
    if not target["ok"]:
        return target, None
    standing, models = standing_runs.handbook_state(core, target["ids"])
    if standing and not standing["paused"]:
        return _plan(core, (standing["provider"], next(iter(models), None)), body, models), standing
    return _plan(core, route, body), standing


def _consent_problem(consent: Any, shown: dict[str, Any]) -> dict[str, Any] | None:
    # A page opened before the plan named its host sends none. Its plan never said where the text goes.
    if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE or "egress_host" not in consent:
        return _error("consent_required")
    for field in ("provider", "egress_host", "scope", "calls"):
        if consent.get(field) != shown[field]:
            return _error("consent_mismatch", reason=f"{field}_changed")
    if consented_models(consent, shown["model"], shown["chain"]) is None:
        return _error("consent_mismatch", reason="chain_changed")
    return None


def _resumable(job: dict[str, Any]) -> bool:
    """A run with a step still to send: it failed, was cut off by a restart, or lost a step of a stored handbook."""
    return job["state"] == FAILED or bool(job.get("lost")) or (job["state"] == RUNNING and job["id"] not in _LIVE)


def job_view(job: dict[str, Any]) -> dict[str, Any]:
    cut_off = job["state"] == RUNNING and job["id"] not in _LIVE
    out = {k: job.get(k) for k in ("id", "key", "language", "subject", "state", "step", "done", "total", "error",
                                   "handbook_id", "status", "provider", "scope", "created_at", "at")}  # fmt: skip
    calls = job.get("calls") or []
    return {
        **out,
        "state": INTERRUPTED if cut_off else job["state"],
        "resumable": _resumable(job),
        # A request left and no answer came back: it may be charged, and starting again sends it again.
        "uncertain": bool(job.get("sent") and cut_off)
        or any(reason in UNCERTAIN for reason in (job.get("lost") or {}).values()),
        "lost": [{"step": step, "reason": reason} for step, reason in (job.get("lost") or {}).items()],
        "calls": len(calls),
        "tokens": {k: sum(int(c[k]) for c in calls) for k in ("input", "output")},
    }


def get_job(library: Any, job_id: str) -> dict[str, Any] | None:
    with _LOCK:
        job = store.jobs(library).get(job_id)
        return None if job is None else job_view(job)


def start(core: Any, route: tuple[str | None, str | None], body: dict[str, Any]) -> dict[str, Any]:
    """Starts a run, or goes on with the stopped run of the same target, sources, answers, provider and reading size.

    A second press while a run of the target works answers with that run and sends nothing. When the last run stopped
    and cannot go on as it was, the new one uses each answer of it whose request would be the same. `restart: true`
    leaves the stopped run: the body is written again, and only what does not depend on the body is used again. That
    wish holds until a body is written. The claims of any earlier run are used while their request would be the same.

    `consent` holds the plan the person saw, also with `standing: true`, which only says who gave the permission. The
    plan is made again here under the lock, and a run that would differ from what was shown is refused.
    """
    target, language = _target(core, body), _language(body)
    if not target["ok"]:
        return target
    library = core.library
    with _LOCK:
        mine = [j for j in store.jobs(library).values() if (j["key"], j["language"]) == (target["key"], language)]
        live = next((j for j in mine if j["id"] in _LIVE), None)
        if live is not None:
            return {"ok": True, "job": job_view(live)}
        router, chain = core.router, None
        if body.get("standing") is True:
            router, provider, chain, refused = standing_runs.handbook(core, target["ids"])
            if refused:
                return refused
            route = provider, next(iter(chain), None)
        shown = _plan(core, route, body, chain)
        if not shown["ok"]:
            return shown
        problem = _consent_problem(body.get("consent"), shown)
        if problem:
            return problem
        ids, provider = [s["id"] for s in shown["sources"]], str(shown["provider"])
        models = consented_models(body["consent"], shown["model"], shown["chain"]) or []
        last = mine[-1] if mine else None
        stopped = last if last is not None and _resumable(last) else None
        restart = body.get("restart") is True
        unmet = stopped and stopped.get("restart") and "write" not in store.steps(library, [stopped["id"]])
        if stopped and not restart and (stopped["scope"], stopped["provider"]) == (shown["scope"], provider):
            job = {**stopped, "sent": None, "lost": {}}
        else:
            job = {"id": f"hbj_{uuid4().hex[:12]}", "key": shown["key"], "language": shown["language"],
                   "subject": shown["subject"], "scope": shown["scope"], "room": shown["room"], "source_ids": ids,
                   "duplicates": shown["duplicates"], "calls": [], "lost": {}, "created_at": store.now(),
                   "restart": restart or bool(unmet), "after": [*stopped.get("after", []), stopped["id"]] if stopped else []}  # fmt: skip
        # A subject that the person typed is not the name of the region.
        typed, region = str(body.get("subject") or "").strip(), shown["key"].removeprefix("region:")
        job["region_name"] = "" if typed else not_theirs(library, region, shown["subject"])
        job.update(state=RUNNING, step="write", done=0, total=None, error=None, provider=provider, models=models)
        run = _Run(core, job, router, shown, models)
        run.save()
        _LIVE.add(job["id"])
        try:
            threading.Thread(target=run.work, name=f"handbook-{job['id']}", daemon=True).start()
        except BaseException:
            _LIVE.discard(job["id"])
            raise
        return {"ok": True, "job": job_view(run.job)}


class _Lost(Exception):
    """A step that has no answer. Its reason is on the job already."""


def _parse_match(text: str) -> dict[str, dict[str, Any]] | None:
    rows = (first_object(text) or {}).get("passages")
    if not isinstance(rows, list):
        return None
    out = {}
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            quotes = row.get("quotes")
            covers = str(row.get("covers") or "").strip().lower()
            out[str(row["id"])] = {
                "covers": covers if covers in COVERS else "none",
                "quotes": [q for q in quotes if isinstance(q, dict)] if isinstance(quotes, list) else [],
            }
    return out or None


def _parse_review(text: str) -> dict[str, Any] | None:
    data = first_object(text)
    if data is None or not isinstance(data.get("questions"), list):
        return None
    unused = data.get("unused")
    return {
        "questions": [q.strip() for q in data["questions"] if isinstance(q, str) and q.strip()][:MAX_QUESTIONS],
        "unused": {
            str(row.get("source")): " ".join(str(row.get("reason") or "").split())[:400]
            for row in (unused if isinstance(unused, list) else [])
            if isinstance(row, dict)
        },
    }


class _Run:
    """One job in its thread. It stands between the steps and the router: every request is written on the job before
    it leaves, so a restart knows which one may be charged."""

    def __init__(self, core: Any, job: dict[str, Any], router: Any, agreed: dict[str, Any], models: list[str]) -> None:
        self.core, self.library, self.job = core, core.library, job
        self._router, self.agreed, self.provider, self.models = router, agreed, str(agreed["provider"]), models
        same = [
            j["id"]
            for j in store.jobs(core.library).values()
            if (j["key"], j["language"]) == (job["key"], job["language"])
        ]
        paid = {step: row for step, row in store.steps(core.library, same).items() if step.startswith("claims:")}
        self.steps: dict[str, dict[str, Any]] = paid | store.steps(core.library, job.get("after") or [])
        if job.get("restart"):
            self.steps.pop("write", None)
        self.steps |= store.steps(core.library, [job["id"]])
        self.spare = MAX_EXTRA_CALLS
        #: Why the last request brought no answer: the guard's reason or the provider's code.
        self.why: str | None = None
        self.lost_calls = LostCalls()

    def __getattr__(self, name: str) -> Any:
        if name == "_router":
            raise AttributeError(name)
        return getattr(self._router, name)

    def save(self, **changes: Any) -> None:
        self.job = store.append(self.library, store.JOBS, {**self.job, **changes, "at": store.now()})

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> Any:
        ids = self.job["source_ids"]
        if self.library.taken_away(ids) or any(self.library.head(sid) is None for sid in ids):
            self.why = "source_deleted"
            raise Stopped(self.why)
        if host_moved(self._router, self.agreed):
            self.why = "egress_host_changed"
            raise Stopped(self.why)
        region = self.job["key"].removeprefix("region:")
        named = self.job["region_name"]
        if named and RegionNames(self.library).taken_back(region, named):
            self.why = "source_changed"
            raise Stopped(self.why)
        self.save(sent=self.job["step"])
        try:
            response = self._router.generate_request(request, **kwargs)
        except Stopped as exc:
            self.why = str(exc) or "stopped"
            self.save(sent=None)
            raise
        except BaseException:
            self.why = "no_answer"
            raise
        self.why = code = getattr(response, "error_code", None)
        if code in REFUSED:  # not a call: the model refused before answering (ADR-087)
            self.save(sent=None)
            return response
        tokens_in, tokens_out = normalize_usage(getattr(response, "usage", None))[:2]
        call = {"step": self.job["step"], "model": getattr(response, "model", None), "error": code,
                "input": int(tokens_in or 0), "output": int(tokens_out or 0),
                "ms": int(getattr(response, "latency_ms", None) or 0)}  # fmt: skip
        self.save(sent=self.job["step"] if code in UNCERTAIN else None, calls=[*self.job["calls"], call])
        return response

    def _charge(self) -> str | None:
        if self.spare <= 0:
            return "calls_used_up"
        self.spare -= 1
        return None

    def _lose(self, step: str, reason: str) -> _Lost:
        self.save(lost={**self.job["lost"], step: reason}, sent=None)
        return _Lost(reason)

    def ask(self, step: str, system: str, prompt: str, parse: Callable[[str], Any], *, prose: bool = False) -> Any:
        """The parsed answer of one step, from the store when it is there. Raises _Lost."""
        made_from = _digest(_MARKER.sub("", f"{self.provider}\n{system}\n{prompt}"))
        kept = self.steps.get(step)
        got = parse(kept["text"]) if kept and kept["made_from"] == made_from else None
        if got is not None:
            return got

        def read(text: str) -> Any:
            answer = parse(text)
            if answer is None and self.job["calls"]:
                self.job["calls"][-1]["unusable"] = True  # paid for, and nothing of it is used
            return answer

        large = self.job["room"] > MATERIAL_BUDGET_CHARS
        metadata: dict[str, Any] = {"purpose": PURPOSE, "lost_calls": self.lost_calls}
        if understand.thinking_off(self.provider, self.models[0] if self.models else None, self._router):
            metadata["extra_body"] = {"enable_thinking": False}
        request = ModelRequest(
            prompt=prompt,
            system=system,
            capability=Capability.FAST.value,
            temperature=None if prose else 0,
            max_tokens=MAX_OUTPUT_TOKENS if large else SMALL_OUTPUT_TOKENS,
            metadata=metadata,
        )
        try:
            response, _attempts, stop, got = walk_json(
                self, request, provider=self.provider, models=self.models, task_type=TASK, parse_fn=read,
                charge=self._charge,
            )  # fmt: skip
        except Stopped as exc:
            raise self._lose(step, str(exc) or "stopped") from exc
        except Exception as exc:
            _log.exception("handbook %s: step %s", self.job["id"], step)
            raise self._lose(step, "no_answer") from exc
        if not got:
            raise self._lose(step, stop or str(getattr(response, "error_code", None) or "empty_answer"))
        if getattr(response, "provider", self.provider) != self.provider:
            raise self._lose(step, "provider_mismatch")
        if prose and getattr(response, "truncated", False):
            raise self._lose(step, "cut_off")
        self.keep(step, made_from, getattr(response, "text", "") or "", getattr(response, "model", None))
        return got

    def keep(self, step: str, made_from: str, text: str, model: Any = None) -> None:
        row = {"type": "step", "job_id": self.job["id"], "step": step, "made_from": made_from, "text": text,
               "model": model}  # fmt: skip
        self.steps[step] = store.append(self.library, store.BOOKS, row)

    def work(self) -> None:
        try:
            made = self._make()
            ended = {"state": DONE, "step": None, "handbook_id": made["id"], "status": made["status"]}
        except _Lost as exc:
            ended = {"state": FAILED, "error": str(exc)}
        except Exception:
            _log.exception("handbook %s", self.job["id"])
            ended = {"state": FAILED, "error": "internal_error"}
        try:
            standing_runs.end(self._router)
        finally:
            # One step for a reader: the last state and the end of the thread.
            with _LOCK:
                try:
                    self.save(**ended)
                except Exception:  # the row stays RUNNING and reads as cut off, so the next press goes on with it
                    _log.exception("handbook %s: its end was not written", self.job["id"])
                finally:
                    _LIVE.discard(self.job["id"])
        place = {"view": "handbook", "id": self.job["key"]}
        self.core.note_job("handbook", ended["state"] == DONE, self.job["id"], place)

    def _make(self) -> dict[str, Any]:
        job = self.job
        read = _read(self.core, job["source_ids"], job["subject"], job["room"])
        sources = [s for s in read if s["text"]]
        replies = _replies(self.library, job["key"])
        scope = _scope({"key": job["key"], "subject": job["subject"]}, job["language"], job["room"], read, replies)
        if scope != job["scope"]:
            raise self._lose("write", "source_changed")
        prompt = writing_request(
            job["subject"],
            job["language"],
            [(s["title"], s["passage"]) for s in sources],
            [(r["question"], r["text"]) for r in replies],
        )
        body = clean_body(self.ask("write", FENCE_RULE, prompt, lambda t: without_reasoning(t).strip(), prose=True))
        passages = split(body)
        if all(p["kind"] in STRUCTURE for p in passages):
            raise self._lose("write", "empty_answer")
        passages, checks = self._match(passages, sources, replies)
        cited = {s["id"]: 0 for s in sources}
        for passage in passages:
            for sid in {c["source_id"] for c in passage["citations"] if c["by"] == "source"}:
                cited[sid] += 1
        unused = [s for s in sources if not cited[s["id"]]]
        review = self._review(body, sources, unused, replies)
        claims = self._claims(sources)
        return self._store(body, passages, checks, read, cited, review, replies, claims)

    def _match(
        self, passages: list[dict[str, Any]], sources: list[dict[str, Any]], replies: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The passages with what each quotes, and every quote check."""
        by_label = {f"S{n}": (s["id"], self.library.segments(s["id"])) for n, s in enumerate(sources, 1)}
        answers = {f"A{n}": (r["question_id"], r["text"]) for n, r in enumerate(replies, 1)}
        shown = [fence("SOURCE", f"S{n} {s['title']}\n\n{s['passage']}") for n, s in enumerate(sources, 1)]
        shown += [fence("ANSWER", f"A{n} {r['question']}\n{r['text']}") for n, r in enumerate(replies, 1)]
        ids = [p["id"] for p in passages if p["kind"] not in STRUCTURE]
        large = self.job["room"] > MATERIAL_BUDGET_CHARS
        size = max(MANY_PASSAGES if large else FEW_PASSAGES, math.ceil(len(ids) / MAX_MATCH_CALLS))
        batches = [ids[i : i + size] for i in range(0, len(ids), size)]
        self.save(step="match", done=1, total=len(batches) + 3)

        def ask(step: str, batch: list[str]) -> dict[str, dict[str, Any]]:
            prompt = "\n\n".join([*shown, "PASSAGES:\n" + fence("PASSAGES", _listed(passages, batch))])
            try:
                entries: dict[str, dict[str, Any]] = self.ask(step, MATCH_SYSTEM, prompt, _parse_match)
            except _Lost:
                return {}
            return {pid: entry for pid, entry in entries.items() if pid in batch}

        found: dict[str, dict[str, Any]] = {}
        for n, batch in enumerate(batches):
            found.update(ask(f"match:{n}", batch))
            self.save(done=self.job["done"] + 1)
        done = {p["id"]: provenance(p, found.get(p["id"]), by_label, answers) for p in passages}
        lost = {pid for n, batch in enumerate(batches) if f"match:{n}" in self.job["lost"] for pid in batch}
        checks = [check for _passage, made in done.values() for check in made]
        # Asked once more: first a passage the answer left out, then one whose every quote was refused. What is still
        # left out after a call of this press waits for the next press, which asks for those only.
        sent = False
        for n in itertools.count():
            left = [pid for pid in ids if pid not in found and pid not in lost]
            open_ = [pid for pid in ids if n == 0 and pid in found and _open(done[pid][0], found[pid])]
            if not left and not open_:
                break
            if n and left and sent:
                self._lose(f"again:{n}", "left_out")
                break
            calls, again = len(self.job["calls"]), [*left, *open_][:size]
            second = ask(f"again:{n}", again)
            sent = len(self.job["calls"]) > calls
            for passage in passages:
                entry = second.get(passage["id"])
                if entry is not None:
                    better, made = provenance(passage, entry, by_label, answers)
                    checks += made
                    if better["citations"] or passage["id"] not in found:
                        done[passage["id"]] = (better, made)
            found |= {pid: entry for pid, entry in second.items() if pid not in found}
            if f"again:{n}" in self.job["lost"]:
                break
        return [done[p["id"]][0] for p in passages], checks

    def _review(
        self, body: str, sources: list[dict[str, Any]], unused: list[dict[str, Any]], replies: list[dict[str, Any]]
    ) -> dict[str, Any]:
        self.save(step="review")
        labels = {s["id"]: f"S{n}" for n, s in enumerate(sources, 1)}
        parts = [fence("DOCUMENT", body)]
        if replies:
            parts.append(fence("ANSWERED", "\n\n".join(f"{r['question']}\n{r['text']}" for r in replies)))
        parts += [fence("UNUSED", f"{labels[s['id']]} {s['title']}\n\n{s['text'][:UNUSED_CHARS]}") for s in unused]
        language = essence.LANGUAGES[self.job["language"]]
        system = f"{REVIEW_SYSTEM} Write the questions and reasons in {language}."
        try:
            review: dict[str, Any] = self.ask("review", system, "\n\n".join(parts), _parse_review)
        except _Lost:
            review = {"questions": [], "unused": {}}
        self.save(done=self.job["done"] + 1)
        return {**review, "unused": {s["id"]: review["unused"].get(labels[s["id"]]) for s in unused}}

    def _claims(self, sources: list[dict[str, Any]]) -> int:
        """ADR-112 point 7: candidate claims, by the reading and the checks of an essence.
        No essence row is written: the region's saved essence stays as it is."""
        self.save(step="claims")
        made = 0
        for n in range(0, len(sources), essence.MAX_SOURCES):
            step, batch = f"claims:{n // essence.MAX_SOURCES}", sources[n : n + essence.MAX_SOURCES]
            # What the first request would hold: a model that reads more of the sources is asked again.
            subset, limit, _budgets = essence.pack_attempts(
                batch, essence.context_window(self, self.provider, self.models)
            )[0]
            shown = essence.catalogue(subset, self.job["subject"], limit=limit)
            made_from = _digest("\n".join([self.provider, self.job["language"], self.job["subject"], json.dumps(shown),
                                           *(f"{s['id']}={s['content_hash']}" for s in batch)]))  # fmt: skip
            if step in self.steps and self.steps[step]["made_from"] == made_from:
                made += int(self.steps[step]["text"])
                continue
            self.why = None
            result = essence.synthesize(
                self, batch, "", self.job["language"], provider=self.provider,
                models=self.models, region_name=self.job["subject"],
            )  # fmt: skip
            if not result["ok"] and result["error"] != "no_logic":
                self._lose(step, str(self.why or result["error"]))
                continue
            essence.locate_quotes(self.library, result)
            count = essence.write_claims(self.library, result)
            self.keep(step, made_from, str(count))
            made += count
        return made

    def _store(
        self,
        body: str,
        passages: list[dict[str, Any]],
        checks: list[dict[str, Any]],
        read: list[dict[str, Any]],
        cited: dict[str, int],
        review: dict[str, Any],
        replies: list[dict[str, Any]],
        claims: int,
    ) -> dict[str, Any]:
        job = self.job
        unchecked = any(p["marks"] == [UNCHECKED] for p in passages)
        # The document does not depend on the claims: a lost claims step is on the job, which can go on with it.
        lost = {s: r for s, r in job["lost"].items() if not s.startswith("claims:")}
        reasons: list[dict[str, Any]] = [{"code": "step_lost", "step": s, "reason": r} for s, r in lost.items()]
        partly = [s["id"] for s in read if s["text"] and s["shown"] != "whole"]
        silent = [s["id"] for s in read if not s["text"]]
        if partly:
            reasons.append({"code": "partly_read", "source_ids": partly})
        if silent:
            reasons.append({"code": "not_read", "source_ids": silent})
        if unchecked:
            reasons.append({"code": "passages_not_checked"})

        def not_used(source: dict[str, Any]) -> dict[str, Any]:
            code = "no_passage" if source["text"] else "no_text" if source["readable"] else "not_read"
            code = "not_checked" if code == "no_passage" and unchecked else code
            return {"id": source["id"], "title": source["title"], "reason": code,
                    "detail": review["unused"].get(source["id"])}  # fmt: skip

        gone = [not_used(s) for s in read if not cited.get(s["id"])]
        for sid in job["duplicates"]:
            title = str((self.library.head(sid) or {}).get("title") or sid)
            gone.append({"id": sid, "title": title, "reason": "same_document", "detail": None})
        everyone = [c for p in passages for c in p["citations"]]
        ident = f"hb_{job['id'].removeprefix('hbj_')}"
        earlier = [h for h in _versions(self.library, job["key"], job["language"]) if h["id"] != ident]
        calls = job["calls"]
        row = store.append(self.library, store.BOOKS, {
            "type": "handbook", "id": ident, "job_id": job["id"], "key": job["key"], "language": job["language"],
            "subject": job["subject"], "version": 1 + max((h["version"] for h in earlier), default=0),
            "pipeline": PIPELINE_VERSION, "status": PARTIAL if reasons else COMPLETE, "reasons": reasons,
            "body": join(passages), "passages": passages,
            "sources": [{**{k: s[k] for k in ("id", "title", "content_hash", "chars_total", "chars_read", "shown")},
                         "cited": cited.get(s["id"], 0)} for s in read],
            "not_used": gone,
            "questions": [{"id": f"q_{_digest(q)[:12]}", "text": q} for q in review["questions"]],
            "answers": [{"question_id": r["question_id"], "question": r["question"], "text": r["text"],
                         "used": sum(c.get("question_id") == r["question_id"] for c in everyone)} for r in replies],
            "quote_check": {"total": len(checks), "verbatim": sum(c["ok"] for c in checks),
                            "rejected": [{k: c[k] for k in ("passage_id", "source_id", "quote", "reason")}
                                         for c in checks if not c["ok"]]},
            "claims": claims, "provider": self.provider, "local": stays_here(self._router, self.provider),
            "models": list(dict.fromkeys(str(c["model"]) for c in calls if c["model"] and not c["error"])),
            "calls": len(calls), "tokens": {k: sum(c[k] for c in calls) for k in ("input", "output")},
        })  # fmt: skip
        self.save(done=job["total"])
        return row


def _listed(passages: list[dict[str, Any]], batch: list[str]) -> str:
    """The passages of one call, each after its id. A heading and a table's first row stand before them without one."""
    out: list[str] = []
    context: list[str] = []
    for passage in passages:
        if passage["kind"] == "heading":
            context = []
        if passage["kind"] in STRUCTURE:
            context.append(passage["text"])
        elif passage["id"] in batch:
            out += [*context, f"[{passage['id']}]\n{passage['text']}"]
            context = []
    return "\n\n".join(out)


def _open(passage: dict[str, Any], entry: dict[str, Any]) -> bool:
    return entry["covers"] != "none" and not passage["citations"]


def _versions(library: Any, key: str, language: str) -> list[dict[str, Any]]:
    """Every stored handbook of a target, the oldest first."""
    mine = [h for h in store.handbooks(library).values() if (h["key"], h["language"]) == (key, language)]
    return sorted(mine, key=lambda h: int(h["version"]))


def _copied(library: Any, row: dict[str, Any], gone: set[str], shown: list[str]) -> Callable[..., bool]:
    """Whether a text of `shown` holds words that only a source in `gone` has, or names one by its title. A deleted
    source keeps its segments on disk; when they cannot be read, everything counts as copied.

    A passage that quotes a source still there (`backed`) needs a run twice as long: a shorter one can be ordinary
    wording that only the deleted source happens to have."""
    sources = {s["id"]: s for s in row["sources"]}
    short, long = COPIED_WEIGHT, 2 * COPIED_WEIGHT
    wanted = {run for text in shown for least in (short, long) for run in runs(text, least)}

    def words(sid: str) -> str:
        return "\n".join([sources[sid]["title"], *(str(_field(s, "text") or "") for s in library.segments(sid))])

    def held(ids: set[str]) -> set[tuple[str, ...]]:
        return {run for sid in ids for least in (short, long) for run in wanted.intersection(runs(words(sid), least))}

    lost = gone & set(sources)
    unreadable = any(sources[sid]["chars_total"] and not library.segments(sid) for sid in lost)
    only = held(lost) - held(set(sources) - lost)
    names = [
        re.compile(rf"[《〈「『“\"]\s*{re.escape(sources[sid]['title'])}\s*[》〉」』”\"]", re.IGNORECASE)
        for sid in lost
    ]
    left = "".join(spelled(words(sid)) for sid in set(sources) - lost)
    titles = [sources[sid]["title"] for sid in lost if weight(sources[sid]["title"]) >= MIN_TITLE_WEIGHT]
    bare = [title for title in map(spelled, titles) if title not in left]

    def copied(text: str, backed: bool = False) -> bool:
        said = spelled(text)
        return (
            unreadable
            or not only.isdisjoint(runs(text, long if backed else short))
            or any(title in said for title in bare)
            or any(name.search(text) for name in names)
        )

    return copied


def _without_removed(library: Any, row: dict[str, Any], gone: set[str]) -> dict[str, Any]:
    """The stored handbook without the quotes, the titles and the copied words of the sources in `gone`, which the
    person deleted.

    A passage goes when it quotes such a source, when the match named the source for it with a quote that was refused,
    when it was never checked, or when it holds words only that source has (`_copied`). It stays in its place without
    text, marked `removed`. A heading or a table's first row also goes with the last passage under it. The reasons and
    the questions made from the sources go too, and every refused quote: the model may have named the wrong source for
    it. The person's own answers stay. An idea told in other words cannot be found this way.
    """
    asked = [a["question"] for a in [*row["answers"], *row["replies"]]]
    details = [s["detail"] for s in row["not_used"] if s["detail"]]
    copied = _copied(library, row, gone, [*(p["text"] for p in row["passages"]), *asked, *details])
    named = {r["passage_id"] for r in row["quote_check"]["rejected"] if r["source_id"] in gone}
    out: list[dict[str, Any]] = []
    for p in row["passages"]:
        cut = p["id"] in named or p["marks"] == [UNCHECKED] or any(c.get("source_id") in gone for c in p["citations"])
        cut = cut or copied(p["text"], backed=any(c.get("source_id") for c in p["citations"]))
        out.append({**p, "text": "", "marks": [REMOVED], "citations": []} if cut else p)
    for n, p in enumerate(out):
        if p["kind"] in ("heading", "table_head"):
            rest = out[n + 1 :]
            ends = (q["kind"] == "heading" if p["kind"] == "heading" else q["block"] != p["block"] for q in rest)
            under = rest[: next((at for at, end in enumerate(ends) if end), len(rest))]
            content = [q["marks"] == [REMOVED] for q in under if q["kind"] not in STRUCTURE]
            if content and all(content):
                out[n] = {**p, "text": "", "marks": [REMOVED]}

    def unnamed(source: dict[str, Any]) -> dict[str, Any]:
        away = source["id"] in gone
        detail = None if away or copied(source["detail"] or "") else source["detail"]
        return {**source, "title": None if away else source["title"], "detail": detail}

    return {
        **row,
        "passages": out,
        "body": join([p for p in out if p["marks"] != [REMOVED]]),
        "sources": [{**s, "title": None} if s["id"] in gone else s for s in row["sources"]],
        "not_used": [unnamed(s) for s in row["not_used"]],
        "questions": [],
        **{
            name: [{**a, "question": None if copied(a["question"]) else a["question"]} for a in row[name]]
            for name in ("answers", "replies")
        },
        "quote_check": {**row["quote_check"], "rejected": []},
    }


def _personal(library: Any, rows: Iterable[dict[str, Any]]) -> set[str]:
    """The stored handbooks that were written from a file which is Personal now (ADR-156)."""
    made = {row["id"]: {s["id"] for s in row["sources"]} for row in rows}
    personal = personal_only(library).among(set().union(*made.values()))
    return {one for one, ids in made.items() if ids & personal}


def _asked(library: Any, key: str, answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """These answers of the person, without the question where only a handbook from a Personal file asks it."""
    books = [h for h in store.handbooks(library).values() if h["key"] == key]
    personal = _personal(library, books)
    asks = {q["id"] for h in books if h["id"] not in personal for q in h["questions"]}
    lost = {q["id"] for h in books if h["id"] in personal for q in h["questions"]} - asks
    return [{**a, "question": ""} if a["question_id"] in lost else a for a in answers]


def _replies(library: Any, key: str) -> list[dict[str, Any]]:
    return _asked(library, key, store.replies(library, key))


def _withheld(row: dict[str, Any], personal: set[str]) -> dict[str, Any]:
    """A handbook written from a Personal file: what it was made of and when, the person's answers, and no word that Sai
    wrote. A source called Personal has no title."""
    listed = {
        name: [{**s, "title": None} if s["id"] in personal else s for s in row[name]]
        for name in ("sources", "not_used")
    }
    return {
        **row,
        **listed,
        "not_used": [{**s, "detail": None} for s in listed["not_used"]],
        **{name: [{**a, "question": None} for a in row[name]] for name in ("answers", "replies")},
        "passages": [],
        "body": "",
        "questions": [],
        "quote_check": {"total": 0, "verbatim": 0, "rejected": []},
    }


def view(core: Any, row: dict[str, Any]) -> dict[str, Any]:
    """A stored handbook as it is shown now: without a deleted source (`_without_removed`), whether its sources changed, and
    which answers it does not have yet."""
    library = core.library
    now = {s["id"]: library.content_hash(s["id"]) if library.head(s["id"]) else None for s in row["sources"]}
    listed = {s["id"] for s in [*row["sources"], *row["not_used"]]}
    away = {sid for sid in listed if library.head(sid) is None}
    gone = away - personal_only(library).back(away)
    changed = any(now[s["id"]] != s["content_hash"] for s in row["sources"])
    stale = "source_removed" if gone & set(now) else "source_changed" if changed else None
    used = {a["question_id"]: a["text"] for a in row["answers"]}
    replies = [
        {
            **{k: r[k] for k in ("question_id", "question", "text")},
            "in_handbook": used.get(r["question_id"]) == r["text"],
        }
        for r in _replies(library, row["key"])
    ]
    row = {**row, "replies": replies, "answers": _asked(library, row["key"], row["answers"])}
    if row["id"] in _personal(library, [row]):
        row, stale = _withheld(row, personal_only(library).among(listed)), SOURCE_PERSONAL
    elif gone:
        row = _without_removed(library, row, gone)
    row.update({name: [{**a, "question": a["question"] or None} for a in row[name]] for name in ("answers", "replies")})
    return {
        **{k: v for k, v in row.items() if k not in ("type", "workspace_id")},
        "sources": [{**s, "available": s["id"] not in away} for s in row["sources"]],
        "stale": stale is not None,
        "stale_reason": stale,
    }


def overview(core: Any, route: tuple[str | None, str | None], body: dict[str, Any]) -> dict[str, Any]:
    """What a region or a set of sources has: the plan of a run, the handbook to show, its versions and the last job.

    The handbook to show is the newest complete one. A newer one that is not complete is named apart, and shown only
    when there is no complete one. One written from a Personal file is the one to show only when there is no other.
    """
    shown, standing = _offered(core, route, body)
    if "key" not in shown:
        return shown
    library = core.library
    language = _language(body)
    versions = _versions(library, shown["key"], language)
    if shown.get("error") in GONE and not versions:
        return shown
    personal = _personal(library, versions)
    versions = [h for h in versions if h["id"] not in personal] or versions
    best = next((h for h in reversed(versions) if h["status"] == COMPLETE), versions[-1] if versions else None)
    newer = versions[-1] if versions and versions[-1] is not best else None
    with _LOCK:
        mine = [j for j in store.jobs(library).values() if (j["key"], j["language"]) == (shown["key"], language)]
        job = job_view(mine[-1]) if mine else None
    brief = ("id", "version", "status", "at", "reasons")
    return {
        "ok": True,
        "preview": {k: v for k, v in shown.items() if k != "room"},
        "standing": standing,
        "handbook": view(core, best) if best else None,
        "newer_partial": {k: newer[k] for k in brief} if newer else None,
        "versions": [{k: h[k] for k in brief} for h in versions],
        "job": job,
    }


def by_id(core: Any, handbook_id: str) -> dict[str, Any] | None:
    row = store.handbooks(core.library).get(handbook_id)
    return view(core, row) if row else None


def reply(core: Any, handbook_id: str, answers: Any) -> dict[str, Any]:
    """The person's answers to the questions of a handbook. They count from the next run on; an empty text takes one back."""
    row = store.handbooks(core.library).get(handbook_id)
    if row is None:
        return _error("not_found")
    if not isinstance(answers, list) or not answers or not all(isinstance(a, dict) for a in answers):
        return _error("answers_required")
    known = {q["id"]: q["text"] for q in row["questions"]}
    known.update({r["question_id"]: r["question"] for r in store.replies(core.library, row["key"])})
    rows = []
    for answer in answers:
        question_id, text = str(answer.get("question_id") or ""), answer.get("text")
        if question_id not in known:
            return _error("question_not_found", question_id=question_id)
        if not isinstance(text, str):
            return _error("answers_required")
        if len(text) > MAX_ANSWER:
            return _error("answer_too_long", question_id=question_id, max=MAX_ANSWER)
        rows.append({"question_id": question_id, "question": known[question_id],
                     "text": re.sub(r"\r\n?", "\n", text).strip()})  # fmt: skip
    for made in rows:
        store.append(
            core.library, store.BOOKS, {"type": "reply", "key": row["key"], "handbook_id": handbook_id, **made}
        )
    return {"ok": True, "handbook": view(core, row)}


__all__ = ["PURPOSE", "by_id", "get_job", "overview", "reply", "start", "view", "writing_request"]
