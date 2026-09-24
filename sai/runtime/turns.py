"""One intentional send = one durable logical turn (RUNTIME-DURABILITY-001).

The client names each send with an opaque `client_turn_id` and reuses it for
every retry of that same send. The transcript itself is the idempotency
record: the USER and ASSISTANT messages of a turn carry the key, and the
cognition job is found by the assistant message's run_id — so the state of a
turn is re-derived from durable stores after any crash or restart, and there
is no second store to keep in step or to clean up (it lives exactly as long as
the transcript does).

Durable points of a turn, in order:
  USER message appended      -> USER_PERSISTED   (retry resumes the answer; never re-appends the user message)
  ASSISTANT message appended -> answer persisted (retry replays it; never calls a model again)
  cognition job appended     -> post-turn queued (retry reuses it; a missing job is enqueued once, by run_id)
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from typing import Any, Optional
from uuid import uuid4

from sai.runtime.cognition_job import JOB_FAILED, JOB_PENDING, JOB_RUNNING, JOB_SUCCEEDED, CognitionJob
from sai.runtime.conversation import ConversationMessage, ConversationStore, MessageRole

#: Opaque, client-generated (a UUID fits); never user text.
CLIENT_TURN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")

USER_PERSISTED = "USER_PERSISTED"
POST_TURN_PENDING = "POST_TURN_PENDING"
POST_TURN_FAILED = "POST_TURN_FAILED"
COMPLETE = "COMPLETE"

# ponytail: fixed lock stripes, so the lock table never grows; two different
# keys that share a stripe just wait for each other (1 in 64). Per-key locks if
# one runtime ever serves many people at once.
_STRIPES = [threading.Lock() for _ in range(64)]


class TurnConflict(Exception):
    """The key already names a different send: fail closed, change nothing."""

    status = 409
    code = "turn_idempotency_conflict"

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code,
                "message": "this client_turn_id already belongs to a different message; use a new id for a new send"}


def valid_client_turn_id(value: Any) -> bool:
    return isinstance(value, str) and bool(CLIENT_TURN_ID_RE.match(value))


def turn_lock(workspace_id: str, client_turn_id: str) -> threading.Lock:
    digest = hashlib.sha256(f"{workspace_id}\0{client_turn_id}".encode()).digest()
    return _STRIPES[digest[0] % len(_STRIPES)]


def new_turn_id() -> str:
    return f"turn_{uuid4().hex[:12]}"


def fingerprint(request: Any) -> str:
    """What makes two requests the same send. The thread is the key's scope,
    not part of this; locale and other presentation hints are left out so a
    harmless retry never looks different."""
    md = request.metadata or {}
    sc = request.selected_context
    material = {
        "input": request.input,
        "capability": request.capability or None,
        "provider": md.get("provider") or None,
        "selected_context": [sc.type, sc.id] if sc else None,
        "attachments": sorted(str(a.get("attachment_id")) for a in md.get("attachments") or []),
        "vision_consent": sorted([str(c.get("provider")), str(c.get("model")), str(c.get("egress_host"))]
                                 for c in md.get("vision_consent") or []),
    }
    blob = json.dumps(material, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def find_turn(conversations: ConversationStore, workspace_id: str, client_turn_id: str,
              thread_id: Optional[str]) -> tuple[Optional[ConversationMessage], Optional[ConversationMessage]]:
    """(user, assistant) of this key in this scope. A key is scoped to its
    thread; a send that started a new thread is found by the same request
    (no thread) and, once known, by that thread too. The same key in another
    thread is another turn."""
    user = assistant = None
    for m in conversations.turn_messages(workspace_id, client_turn_id):
        in_scope = m.thread_id == thread_id if thread_id else bool(m.metadata.get("turn_new_thread"))
        if in_scope and m.role == MessageRole.USER.value and user is None:
            user = m
    if user is not None:
        turn_id = user.metadata.get("turn_id")
        for m in conversations.turn_messages(workspace_id, client_turn_id):
            if m.role == MessageRole.ASSISTANT.value and m.metadata.get("turn_id") == turn_id:
                assistant = m
                break
    return user, assistant


_JOB_STATUS = {JOB_PENDING: "queued", JOB_RUNNING: "running", JOB_SUCCEEDED: "succeeded", JOB_FAILED: "failed"}


def turn_view(user: ConversationMessage, assistant: Optional[ConversationMessage], job: Optional[CognitionJob],
              *, replayed: bool, job_reused: bool = False, enqueue_failed: bool = False) -> dict[str, Any]:
    """The machine-readable state of one logical turn — ids and states only."""
    md = user.metadata
    if assistant is None:
        state, post = USER_PERSISTED, "not_started"
    elif assistant.metadata.get("status") == "error" or assistant.metadata.get("post_turn") != "async":
        state, post = COMPLETE, "not_applicable"  # an error answer, or cognition ran inline
    elif job is None:
        state, post = POST_TURN_FAILED, "enqueue_failed" if enqueue_failed else "missing"
    else:
        post = _JOB_STATUS.get(job.status, "queued")
        state = {"succeeded": COMPLETE, "failed": POST_TURN_FAILED}.get(post, POST_TURN_PENDING)
    return {
        "client_turn_id": md.get("client_turn_id"),
        "turn_id": md.get("turn_id"),
        "thread_id": user.thread_id,
        "user_message_id": user.id,
        "assistant_message_id": assistant.id if assistant else None,
        "run_id": assistant.run_id if assistant else None,
        "state": state,
        "post_turn_status": post,
        # a same-key retry fixes it: resume the answer, or enqueue the missing job
        "reconciliation_needed": state == USER_PERSISTED or post in ("missing", "enqueue_failed"),
        "cognition_job_id": job.id if job else None,
        "cognition_job_reused": job_reused,
        "replayed": replayed,
    }


__all__ = ["CLIENT_TURN_ID_RE", "COMPLETE", "POST_TURN_FAILED", "POST_TURN_PENDING", "USER_PERSISTED",
           "TurnConflict", "find_turn", "fingerprint", "new_turn_id", "turn_lock", "turn_view",
           "valid_client_turn_id"]
