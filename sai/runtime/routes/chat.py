"""Chat and its records: /v1/chat, /v1/conversations, /v1/turns, /v1/runs, /v1/hints, /v1/events, /v1/cognition."""

from __future__ import annotations

import logging
import select
import socket
import threading
from typing import Any, cast

from sai.attachments import AttachmentError
from sai.errors import PersistenceError
from sai.runtime import http_input, turns
from sai.runtime.core import SaiCore
from sai.runtime.local_dates import LocalDateError
from sai.runtime.outward_json import encode_json
from sai.runtime.routes._handler import Body, Handler, Qs
from sai.runtime.schema import SaiRequest, SaiResponse, SelectedContext
from sai.runtime.self_portrait.schema import clip
from sai.runtime.turn_stream import PING, TurnEvent, TurnPhase, TurnStream, current_turn_stream, encode_event
from sai.runtime.weekly import monday_of

JOB_STREAM_PING_S = 15.0
#: (workspace, client_turn_id, stream) of each turn being streamed, for the stop request.
_LIVE: set[tuple[str, str | None, TurnStream]] = set()


def _job_stream(h: Handler, core: Any) -> None:
    """SAI-474: GET /v1/events?stream=jobs pushes each background-job ending as a server-sent event. The browser
    reconnects by itself; every (re)connect first sends the latest endings, and the page drops the ids it has."""
    import queue

    box: queue.Queue[dict[str, Any]] = queue.Queue()
    stop = core.watch_jobs(box.put)
    try:
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream; charset=utf-8")
        h.send_header("Cache-Control", "no-store")
        h._cors()
        h.send_header("Connection", "close")
        h.end_headers()
        batch = core.job_events()
        while True:
            for event in batch:
                h.wfile.write(f"id: {event['event_id']}\nevent: job\ndata: ".encode() + encode_json(event) + b"\n\n")
            if not batch:
                h.wfile.write(PING)
            h.wfile.flush()
            try:
                batch = [box.get(timeout=JOB_STREAM_PING_S)]
            except queue.Empty:
                batch = []
    except OSError:
        pass
    finally:
        stop()
        h._force_close = True
        h.close_connection = True


def _get(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/turns/"):
        # RUNTIME-DURABILITY-001: the authoritative answer to "did my message arrive?". Unknown, foreign
        # and malformed keys all read as not found.
        key = path[len("/v1/turns/") :]
        thread = (cast("list[str | None] | None", qs.get("thread_id")) or [None])[0]
        status: dict[str, Any] | str | None = core.turn_status(key, thread) if turns.valid_client_turn_id(key) else None
        if status is None:
            h._json(404, {"ok": False, "error": "turn_not_found"})
        else:
            h._json(200, {"ok": True, "turn": status})
        return

    if path == "/v1/events" and qs.get("stream") == ["jobs"]:
        _job_stream(h, core)
        return

    if path == "/v1/events":
        limit = h._bounded_int(qs, "limit", 100, 1, 500)
        if limit is None:
            h._json(400, {"ok": False, "error": "invalid_limit"})
            return
        run_id = (cast("list[str | None] | None", qs.get("run_id")) or [None])[0]
        if run_id:
            events = core.get_events_for_run(run_id)
        else:
            events = core.recent_events(limit)
        h._json(
            200,
            {
                "ok": True,
                "count": len(events),
                "events": events,
            },
        )
        return

    if path.startswith("/v1/runs/") and path.endswith("/summary"):
        run_id = path[len("/v1/runs/") : -len("/summary")]
        summary = core.run_summary(run_id)
        used = [core.personal_context.get(item_id) for item_id in summary.get("personal_context_used") or []]
        # Read now and never stored with the run: one that the person took away since is None.
        summary["personal_context_titles"] = [
            (i.title.strip() or clip(i.content, 40))
            if i and i.status == "active" and i.workspace_id == core.workspace_id
            else None
            for i in used
        ]
        h._json(200, {"ok": True, "summary": summary})
        return

    if path.startswith("/v1/runs/") and path.endswith("/hints"):
        if not h._ui_request_allowed():
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        run_id = path[len("/v1/runs/") : -len("/hints")]
        h._json(200, {"ok": True, "hints": core.hints.for_run(core, run_id)})
        return

    if path == "/v1/hints/weekly":
        offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
        if offset is None:
            h._json(400, {"ok": False, "error": "invalid_tz_offset"})
            return
        try:
            monday = monday_of((qs.get("week") or [""])[0] or None, offset)
        except LocalDateError as err:
            h._json(err.status, {"ok": False, "error": err.code})
            return
        h._json(200, {"ok": True, **core.hints.week(core.workspace_id, monday, offset)})
        return

    if path.startswith("/v1/runs/") and path.endswith("/outcome"):
        run_id = path[len("/v1/runs/") : -len("/outcome")]
        outcome = core.get_outcome(run_id)
        if outcome is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "outcome": outcome})
        return

    if path == "/v1/conversations":
        limit = h._bounded_int(qs, "limit", 50, 1, 500)
        if limit is None:
            h._json(400, {"ok": False, "error": "invalid_limit"})
            return
        status = (cast("list[str | None] | None", qs.get("status")) or [None])[0]
        threads = core.list_threads(status=status, limit=limit)
        h._json(200, {"ok": True, "count": len(threads), "threads": threads})
        return

    if path.startswith("/v1/conversations/") and path.endswith("/messages"):
        thread_id = path[len("/v1/conversations/") : -len("/messages")]
        if (cast("list[str | None] | None", qs.get("limit")) or [None])[0] is None:
            message_limit = None
        else:
            message_limit = h._bounded_int(qs, "limit", 1, 1, 500)
            if message_limit is None:
                h._json(400, {"ok": False, "error": "invalid_limit"})
                return
        messages = core.list_thread_messages(thread_id, limit=message_limit)
        if messages is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "count": len(messages), "messages": messages})
        return

    if path.startswith("/v1/conversations/"):
        thread_id = path[len("/v1/conversations/") :]
        detail = core.get_thread(thread_id)
        if detail is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "thread": detail})
        return

    if path.startswith("/v1/cognition/jobs/"):
        prefix = "/v1/cognition/jobs/"
        job_id = path[len(prefix) :]
        job = core.cognition_jobs.get(job_id)
        if job is None or job.workspace_id != core.workspace_id:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "job": job.to_summary_dict()})
        return

    if path == "/v1/cognition/jobs":
        # WORLD-UI-003: Home replays an older turn from its run_id, so ?run_id= finds that job outside
        # the recent window.
        run_id = (cast("list[str | None] | None", qs.get("run_id")) or [None])[0]
        if run_id:
            job = core.cognition_jobs.get_for_run(str(run_id), workspace_id=core.workspace_id)
            jobs = [job] if job is not None else []
            h._json(200, {"ok": True, "count": len(jobs), "jobs": [j.to_summary_dict() for j in jobs]})
            return
        limit = h._bounded_int(qs, "limit", 20, 1, 500)
        if limit is None:
            h._json(400, {"ok": False, "error": "invalid_limit"})
            return
        jobs = core.cognition_jobs.list_recent(workspace_id=core.workspace_id, limit=limit)
        h._json(200, {"ok": True, "count": len(jobs), "jobs": [j.to_summary_dict() for j in jobs]})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _chat_body(core: SaiCore, resp: SaiResponse, thread_payload: dict[str, Any]) -> dict[str, Any]:
    turn = resp.metadata.get("turn")
    replayed = bool(turn and turn.get("replayed"))
    return {
        "thread": thread_payload,
        "ok": resp.status != "error",
        "response": resp.to_safe_dict(),
        "run_summary": core.run_summary(resp.run_id),
        "events": [] if replayed else core.get_events_for_run(resp.run_id),
        "turn": turn,
    }


def _run_chat(
    core: SaiCore, req: SaiRequest, *, thread_id: Any, client_turn_id: Any, attachments: list[Any]
) -> tuple[int, dict[str, Any]]:
    """One turn as the status and body both transports send. It never raises: a failure nobody
    listed is logged here, because the stream has already answered 200 and can only send an event."""
    try:
        try:
            # WORLD-001E.2: cognition runs as a durable background job, so the answer returns at once.
            resp, thread_payload = core.chat(
                req,
                thread_id=str(thread_id) if thread_id else None,
                async_cognition=True,
                client_turn_id=client_turn_id,
                attachment_records=attachments or None,
            )
        except KeyError:
            return 404, {"ok": False, "error": "thread_not_found"}
        except turns.TurnConflict as exc:
            return exc.status, exc.payload()
        except PersistenceError as exc:
            return 500, {"ok": False, "error": str(exc), "durable": False}
        return 200, _chat_body(core, resp, thread_payload)
    except Exception:
        logging.getLogger(__name__).exception("chat turn failed")
        return 500, {"ok": False, "error": "internal_error"}


def _watch_client(conn: Any, stream: TurnStream, stop: threading.Event) -> None:
    """A client that has gone stops the turn. The 15s ping is only a keepalive."""
    while not stop.is_set():
        try:
            ready, _, _ = select.select([conn], [], [], 0.05)
        except (OSError, ValueError):
            stream.abort()
            return
        if not ready or stop.is_set():
            continue
        try:
            peeked = conn.recv(1, socket.MSG_PEEK)
        except OSError:
            stream.abort()
            return
        if peeked == b"":
            stream.abort()
            return


def _chat_stream(
    h: Handler,
    core: SaiCore,
    req: SaiRequest,
    *,
    thread_id: Any,
    client_turn_id: Any,
    attachments: list[Any],
) -> None:
    # On Windows a connection that the server ends first can be reset (ADR-052). Chunks mark the end of the
    # answer, so the client ends the connection or uses it again. HTTP/1.0 has no chunks.
    chunked = h.request_version >= "HTTP/1.1"
    dead = ended = False
    io = threading.Lock()
    holder: dict[str, TurnStream] = {}

    def write(raw: bytes, *, last: bool = False) -> bool:
        nonlocal dead
        with io:
            if dead:
                return False
            try:
                h.wfile.write(b"%x\r\n%b\r\n" % (len(raw), raw) if chunked else raw)
                h.wfile.flush()
                dead = last  # a ping after the last chunk would start the next response
                return True
            except (OSError, ValueError):
                dead = True
        found = holder.get("stream")
        if found is not None:
            found.abort()
        return False

    def emit(event: TurnEvent) -> None:
        write(encode_event(event))

    stream = TurnStream(emit)
    holder["stream"] = stream
    token = current_turn_stream.set(stream)
    stop_ping = threading.Event()
    live = (core.workspace_id, client_turn_id, stream)
    _LIVE.add(live)

    def pinger() -> None:
        while not stop_ping.wait(JOB_STREAM_PING_S):
            if not write(PING):
                return

    try:
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream; charset=utf-8")
        h.send_header("Cache-Control", "no-store")
        h._cors()
        if chunked:
            h.send_header("Transfer-Encoding", "chunked")
        else:
            h._force_close = True
        h._send_connection_header()
        h.end_headers()
        threading.Thread(target=pinger, name="sai-turn-ping", daemon=True).start()
        threading.Thread(
            target=_watch_client, args=(h.connection, stream, stop_ping), name="sai-turn-stop", daemon=True
        ).start()
        status, body = _run_chat(core, req, thread_id=thread_id, client_turn_id=client_turn_id, attachments=attachments)
        if status == 200:
            stream.answer(body)
        elif body.get("error") == "internal_error":
            stream.abort()  # no `end` event: that is how the client knows that the answer broke off
        else:
            stream.fail(body)
        if stream.phase not in (TurnPhase.ENDED, TurnPhase.ABORTED):
            stream.end()
        stop_ping.set()  # before the last chunk: the next request must not reach _watch_client
        ended = write(b"", last=True)
    except OSError:
        # Only the socket: _run_chat turns every failure of the turn into a body.
        stream.abort()
    finally:
        stop_ping.set()
        _LIVE.discard(live)
        current_turn_stream.reset(token)
        if not ended:
            h._force_close = True
            h.close_connection = True


def _not_an_object(h: Handler, value: Any, field: str) -> bool:
    """True after answering 400 when `value` is present but not a JSON object."""
    if value is None or isinstance(value, dict):
        return False
    h._json(400, {"ok": False, "error": "invalid_metadata", "field": field})
    return True


def _chat_request(h: Handler, core: SaiCore, data: Body) -> tuple[SaiRequest, list[Any]] | None:
    """The turn a /v1/chat body asks for, with its resolved attachments. None after answering a refusal."""
    selected = None
    sc = data.get("selected_context")
    if _not_an_object(h, data.get("metadata"), "metadata") or (
        isinstance(sc, dict) and _not_an_object(h, sc.get("metadata"), "selected_context.metadata")
    ):
        return None
    if isinstance(sc, dict) and sc.get("type") and sc.get("id") and sc.get("label"):
        selected = SelectedContext(
            type=str(sc["type"]),
            id=str(sc["id"]),
            label=str(sc["label"]),
            summary=sc.get("summary"),
            metadata=dict(sc.get("metadata") or {}),
        )
    text = str(data.get("input") or data.get("message") or "")
    # SEC-RUNTIME-INPUT-001: oversize input is refused, never truncated.
    try:
        http_input.check_chat_input(text)
    except http_input.BodyError as exc:
        h._json(exc.status, exc.payload())
        return None
    # RUNTIME-CHAT-003A: attachments resolve before any model work, and only their summaries go on.
    attachments = []
    if data.get("attachment_ids") is not None:
        try:
            attachments = core.attachments.resolve_for_message(data.get("attachment_ids"), core.workspace_id)
        except AttachmentError as exc:
            h._json(exc.status, exc.payload())
            return None
    # LIVING-004B: internal "_" keys and the research switch are the
    # runtime's, never the client's free-form metadata.
    client_md = {
        k: v
        for k, v in dict(data.get("metadata") or {}).items()
        if not str(k).startswith("_") and k not in ("research_mode", "search_consent")
    }
    if "research_reinclude" in client_md:
        client_md["research_reinclude"] = [
            {"research_run_id": str(r["research_run_id"])[:64], "content_hash": str(r["content_hash"])[:128]}
            for r in (client_md["research_reinclude"] if isinstance(client_md["research_reinclude"], list) else [])
            if isinstance(r, dict)
            and isinstance(r.get("research_run_id"), str)
            and isinstance(r.get("content_hash"), str)
        ][:8]
    if "research_references" in client_md:
        refs = client_md["research_references"]
        client_md["research_references"] = [
            str(r)[:64] for r in (refs if isinstance(refs, list) else []) if isinstance(r, str)
        ][:8]
    req = SaiRequest(
        input=text,
        capability=data.get("capability"),
        selected_context=selected,
        metadata=client_md,
        locale=data.get("locale"),
    )
    if data.get("research_mode") is True:
        req.metadata["_research_mode"] = True
    # LIVING-004C: the per-run web-search grant, top-level only, typed, never inferred.
    grant = data.get("search_consent")
    if isinstance(grant, dict):
        req.metadata["_search_consent"] = {
            "granted": grant.get("granted") is True,
            "provider": str(grant.get("provider") or "")[:40],
            "egress_host": str(grant.get("egress_host") or "")[:120],
            "max_searches": grant.get("max_searches")
            if isinstance(grant.get("max_searches"), int) and not isinstance(grant.get("max_searches"), bool)
            else None,
        }
    if data.get("provider") and "provider" not in req.metadata:
        req.metadata["provider"] = str(data["provider"])
    if attachments:
        req.metadata["attachments"] = [a.summary() for a in attachments]
    # RUNTIME-CHAT-003D: the image-egress routes the person approved for this message. Core sends
    # no image anywhere else.
    consent = data.get("vision_consent")
    if isinstance(consent, list):
        req.metadata["vision_consent"] = [
            {k: str(c.get(k) or "")[:200] for k in ("provider", "model", "egress_host")}
            for c in consent[:4]
            if isinstance(c, dict)
        ]
    return req, attachments


def _post(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/conversations/") and path.endswith("/open"):
        thread_id = path[len("/v1/conversations/") : -len("/open")]
        detail = core.get_thread(thread_id)
        if detail is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "thread": detail})
        return

    if path.startswith("/v1/turns/") and path.endswith("/stop"):
        # A local filter can lose the close of a client that has gone, so the stop button also asks.
        key = path[len("/v1/turns/") : -len("/stop")]
        found = [s for workspace, turn, s in list(_LIVE) if (workspace, turn) == (core.workspace_id, key)]
        for stream in found:
            stream.abort()
        h._json(200, {"ok": True, "stopping": bool(found)})
        return

    if path == "/v1/chat":
        built = _chat_request(h, core, data)
        if built is None:
            return
        req, attachments = built
        # RUNTIME-DURABILITY-001: one key per intentional send, reused on retry.
        client_turn_id = data.get("client_turn_id")
        if client_turn_id is not None and not turns.valid_client_turn_id(client_turn_id):
            h._json(
                400,
                {
                    "ok": False,
                    "error": "invalid_client_turn_id",
                    "message": "client_turn_id must be 8-64 characters of A-Z a-z 0-9 _ -",
                },
            )
            return
        thread_id = cast(Any, data.get("thread_id"))
        if data.get("stream") is True:
            _chat_stream(h, core, req, thread_id=thread_id, client_turn_id=client_turn_id, attachments=attachments)
        else:
            h._json(*_run_chat(core, req, thread_id=thread_id, client_turn_id=client_turn_id, attachments=attachments))
        return

    if path.startswith("/v1/hints/") and path.endswith("/feedback"):
        useful = data.get("useful")
        if not isinstance(useful, bool):
            h._json(400, {"ok": False, "error": "useful_required"})
            return
        try:
            known = core.hints.choose(core.workspace_id, path[len("/v1/hints/") : -len("/feedback")], useful)
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        h._json(*(200, {"ok": True, "useful": useful}) if known else (404, {"ok": False, "error": "not_found"}))
        return

    if path.startswith("/v1/runs/") and path.endswith("/outcome"):
        run_id = path[len("/v1/runs/") : -len("/outcome")]
        if _not_an_object(h, data.get("metadata"), "metadata"):
            return
        try:
            result = core.record_outcome(
                run_id,
                outcome_type=str(data.get("outcome_type") or "SUCCESS"),
                feedback=str(data.get("feedback") or ""),
                result=data.get("result"),
                rating=data.get("rating"),
                user_confirmed=data.get("user_confirmed") is True,
                metadata=dict(data.get("metadata") or {}),
            )
        except PermissionError:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        h._json(200, {"ok": True, **result})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _patch(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/conversations/"):
        prefix = "/v1/conversations/"
        thread_id = path[len(prefix) :]
        try:
            thread = core.update_thread(
                thread_id,
                title=data.get("title"),
                status=str(data["status"]).upper() if data.get("status") else None,
            )
            h._json(200, {"ok": True, "thread": thread})
        except KeyError:
            h._json(404, {"ok": False, "error": "not_found"})
        except ValueError as exc:
            h._json(400, {"ok": False, "error": str(exc)})
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _delete(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/conversations/"):
        prefix = "/v1/conversations/"
        thread_id = path[len(prefix) :]
        try:
            h._json(200, {"ok": True, "thread": core.delete_thread(thread_id)})
        except KeyError:
            h._json(404, {"ok": False, "error": "not_found"})
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        _get(h, core, path, qs, data)
    elif method == "POST":
        _post(h, core, path, qs, data)
    elif method == "PATCH":
        _patch(h, core, path, qs, data)
    elif method == "DELETE":
        _delete(h, core, path, qs, data)
    else:
        h._json(404, {"ok": False, "error": "not_found"})
