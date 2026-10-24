"""RUNTIME-DURABILITY-001 — one intentional send = one durable logical turn.

Deterministic, in-process failure injection at every durable boundary
(USER append -> answer -> ASSISTANT append -> cognition enqueue), restarts as
a fresh SaiCore over the same stores, and real threads for concurrency. HTTP
wiring is driven through the real request handler over an in-memory socket:
no TCP, so RUNTIME-NET-001 (loopback resets on this machine) cannot make a
correctness result pass or fail. Every case counts messages, answer-model
calls, jobs and downstream effects — not only status codes.
"""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.errors import PersistenceError
from sai.runtime import turns
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.conversation import ConversationStore, MessageRole
from sai.runtime.schema import SaiRequest
from tests.isolation import FakeVision, isolated_core
from tests.test_runtime_chat_003b import up
from tests.test_runtime_chat_003c import image
from tests.test_world_001e2 import TURN_TEXT, WORKSPACE, build_core

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


KEY = "ctid_0001-aaaa"


def core_at(tmp_path: Path, **kwargs: Any):
    """A core whose transcript and job queue persist under tmp_path — calling
    it twice is a process restart over the same durable state."""
    core, growth_router, world_router = build_core(tmp_path, **kwargs)
    core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conversations")
    return core, growth_router, world_router


def spy_answers(core, monkeypatch) -> list[str]:
    calls: list[str] = []
    real = core.router.generate_request

    def spy(request, **kw):
        calls.append(request.prompt)
        return real(request, **kw)

    monkeypatch.setattr(core.router, "generate_request", spy)
    return calls


def send(core, key: Optional[str] = KEY, text: str = TURN_TEXT, thread_id: Optional[str] = None, **meta):
    return core.chat(SaiRequest(input=text, metadata=dict(meta)), thread_id=thread_id,
                     async_cognition=True, client_turn_id=key)


def counts(core, thread_id: str) -> tuple[int, int]:
    msgs = core.conversations.list_messages(thread_id)
    return (sum(m.role == MessageRole.USER.value for m in msgs),
            sum(m.role == MessageRole.ASSISTANT.value for m in msgs))


def jobs(core) -> int:
    return len(core.cognition_jobs.list_recent(limit=1000))


def effects(core) -> tuple[int, int, int]:
    return (core.growth.growth.stats()["events"],
            len(core.personal_context.list_active(workspace_id=WORKSPACE)),
            len(core.domain_candidates.list_active(workspace_id=WORKSPACE)))


# -- 1-5, 16, 22: key contract ----------------------------------------------------------------


def test_1_first_send_is_one_turn_with_stable_ids(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    resp, thread = send(core)
    t = resp.metadata["turn"]
    assert counts(core, thread["id"]) == (1, 1) and len(calls) == 1 and jobs(core) == 1
    assert t["client_turn_id"] == KEY and t["turn_id"].startswith("turn_") and t["replayed"] is False
    assert t["state"] == turns.POST_TURN_PENDING and t["post_turn_status"] == "queued"
    assert t["cognition_job_id"] == resp.metadata["cognition"]["job_id"]


def test_2_16_same_key_retries_replay_without_a_model_call(tmp_path, monkeypatch):
    core, growth_router, world_router = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    first, thread = send(core)
    CognitionWorker(core=core).process_job(core.cognition_jobs.get(first.metadata["cognition"]["job_id"]))
    before = effects(core)
    for _ in range(5):  # 16: N retries
        again, again_thread = send(core)
        t = again.metadata["turn"]
        assert again.text == first.text and again.run_id == first.run_id and again_thread["id"] == thread["id"]
        assert t["replayed"] and t["assistant_message_id"] == first.metadata["turn"]["assistant_message_id"]
        assert t["state"] == turns.COMPLETE and t["cognition_job_reused"]
    assert counts(core, thread["id"]) == (1, 1) and len(calls) == 1 and jobs(core) == 1
    assert effects(core) == before and len(growth_router.requests) == 1 and len(world_router.requests) == 1


@pytest.mark.parametrize("change", [
    {"text": TURN_TEXT + "?"},                                   # 3 different text
    {"provider": "someone-else"},                                # 5 different model/provider selection
    {"vision_consent": [{"provider": "x", "model": "y", "egress_host": "z"}]},  # changed image route
])
def test_3_5_same_key_different_payload_is_a_conflict(tmp_path, monkeypatch, change):
    core, *_ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    _, thread = send(core)
    with pytest.raises(turns.TurnConflict):
        send(core, text=change.pop("text", TURN_TEXT), thread_id=None, **change)
    assert counts(core, thread["id"]) == (1, 1) and len(calls) == 1 and jobs(core) == 1


def test_4_same_key_different_attachments_is_a_conflict(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    a = up(core.attachments, b"first file", "a.txt")
    b = up(core.attachments, b"second file", "b.txt")
    req = lambda recs: SaiRequest(input="看附件", metadata={"attachments": [r.summary() for r in recs]})  # noqa: E731
    _, thread = core.chat(req([a]), async_cognition=True, client_turn_id=KEY, attachment_records=[a])
    with pytest.raises(turns.TurnConflict):
        core.chat(req([a, b]), async_cognition=True, client_turn_id=KEY, attachment_records=[a, b])
    assert counts(core, thread["id"]) == (1, 1)
    assert core.attachments.resolve(b.attachment_id, core.workspace_id).state == "UPLOADED"  # untouched


def test_22_no_key_is_the_old_behavior(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    first, thread = send(core, key=None)
    send(core, key=None, thread_id=thread["id"])
    assert "turn" not in first.metadata and counts(core, thread["id"]) == (2, 2) and len(calls) == 2


def test_18_different_keys_same_text_are_two_sends(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    _, thread = send(core, key="ctid_one-00001")
    send(core, key="ctid_two-00002", thread_id=thread["id"])
    assert counts(core, thread["id"]) == (2, 2) and jobs(core) == 2


@pytest.mark.parametrize("bad", ["short", "has space here", "x" * 65, "日本語のキー12345", "-leading-dash", 42, None])
def test_key_format_is_bounded(bad):
    assert not turns.valid_client_turn_id(bad)


# -- 6, 7, 12: failures before the answer is saved --------------------------------------------


def test_6_7_failure_before_answer_resumes_without_a_second_user_message(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    real = core.handle
    monkeypatch.setattr(core, "handle", lambda request: (_ for _ in ()).throw(RuntimeError("provider exploded")))
    with pytest.raises(RuntimeError):
        send(core)
    status = core.turn_status(KEY)
    assert status["state"] == turns.USER_PERSISTED and status["reconciliation_needed"]
    monkeypatch.setattr(core, "handle", real)
    resp, thread = send(core)
    assert counts(core, thread["id"]) == (1, 1) and len(calls) == 1 and jobs(core) == 1
    assert resp.metadata["turn"]["user_message_id"] == status["user_message_id"]


def test_12_restart_after_user_persisted_resumes_once(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(core, "handle", lambda request: (_ for _ in ()).throw(RuntimeError("process died")))
    with pytest.raises(RuntimeError):
        send(core)
    restarted, *_ = core_at(tmp_path)  # a new process over the same stores
    calls = spy_answers(restarted, monkeypatch)
    resp, thread = send(restarted)
    assert counts(restarted, thread["id"]) == (1, 1) and len(calls) == 1
    # the model saw the user's message once, not the saved copy plus the resend
    assert calls[0].count(TURN_TEXT) == 1
    assert [t.role for t in restarted.session.turns] == ["user", "assistant"]


def test_error_answer_is_a_saved_answer(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    real = core.handle

    def failing(request):
        resp = real(request)
        resp.status = "error"
        return resp

    monkeypatch.setattr(core, "handle", failing)
    first, thread = send(core)
    monkeypatch.setattr(core, "handle", real)
    again, _ = send(core)
    assert again.metadata["turn"]["replayed"] and again.status == "error"
    assert again.metadata["turn"]["post_turn_status"] == "not_applicable" and jobs(core) == 0
    assert counts(core, thread["id"]) == (1, 1)


# -- 8, 9-11, 13, 14, 24: failures after the answer is saved -----------------------------------


def test_8_failure_after_the_answer_is_saved_still_returns_it(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(core.conversations, "update_thread",
                        lambda *a, **k: (_ for _ in ()).throw(PersistenceError(subsystem="x", operation="y",
                                                                                path_category="z", cause=OSError())))
    resp, thread = send(core)
    assert resp.status != "error" and resp.metadata["turn"]["state"] == turns.POST_TURN_PENDING


def _fail_enqueue(core, monkeypatch, *, after_write: bool = False):
    real = core.cognition_jobs.enqueue

    def broken(**kw):
        if after_write:
            real(**kw)  # 11: the job is written, the acknowledgement is lost
        raise PersistenceError(subsystem="cognition_job_store", operation="append",
                               path_category="cognition_jobs", cause=OSError("disk"))

    monkeypatch.setattr(core.cognition_jobs, "enqueue", broken)
    return real


def test_9_10_enqueue_failure_is_partial_success_and_retry_adds_only_the_job(tmp_path, monkeypatch):
    core, growth_router, _ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    real = _fail_enqueue(core, monkeypatch)
    resp, thread = send(core)
    t = resp.metadata["turn"]
    assert resp.status != "error" and resp.text  # the visible answer is not lost
    assert t["state"] == turns.POST_TURN_FAILED and t["post_turn_status"] == "enqueue_failed"
    assert t["reconciliation_needed"] and resp.metadata["cognition"]["status"] == "ENQUEUE_FAILED"
    assert jobs(core) == 0
    monkeypatch.setattr(core.cognition_jobs, "enqueue", real)
    again, _ = send(core)
    job = core.cognition_jobs.get(again.metadata["turn"]["cognition_job_id"])
    assert again.metadata["turn"]["replayed"] and not again.metadata["turn"]["cognition_job_reused"]
    assert counts(core, thread["id"]) == (1, 1) and len(calls) == 1 and jobs(core) == 1
    assert job.assistant_text == resp.text and job.run_id == resp.run_id and job.user_text == TURN_TEXT
    CognitionWorker(core=core).process_job(job)
    send(core)  # 25: a further retry adds nothing downstream
    assert jobs(core) == 1 and len(growth_router.requests) == 1


def test_11_job_written_but_ack_lost_is_found_not_duplicated(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    real = _fail_enqueue(core, monkeypatch, after_write=True)
    resp, _ = send(core)
    assert resp.metadata["turn"]["post_turn_status"] == "enqueue_failed"
    monkeypatch.setattr(core.cognition_jobs, "enqueue", real)
    again, _ = send(core)
    assert again.metadata["turn"]["cognition_job_reused"] and jobs(core) == 1


def test_13_24_restart_between_answer_and_enqueue_reconciles_once(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    _fail_enqueue(core, monkeypatch)
    resp, thread = send(core)
    restarted, *_ = core_at(tmp_path)
    status = restarted.turn_status(KEY)  # 24: the partial state is visible after restart
    assert status["state"] == turns.POST_TURN_FAILED and status["post_turn_status"] == "missing"
    assert status["reconciliation_needed"] and status["assistant_message_id"]
    calls = spy_answers(restarted, monkeypatch)
    again, _ = send(restarted)
    assert again.text == resp.text and len(calls) == 0 and jobs(restarted) == 1
    assert counts(restarted, thread["id"]) == (1, 1)


def test_14_15_restart_after_job_queued_and_worker_retry_add_no_effects(tmp_path, monkeypatch):
    core, growth_router, world_router = core_at(tmp_path)
    resp, _ = send(core)
    restarted, g2, w2 = core_at(tmp_path)
    again, _ = send(restarted)
    assert again.metadata["turn"]["cognition_job_reused"] and jobs(restarted) == 1
    worker = CognitionWorker(core=restarted)
    job = restarted.cognition_jobs.get(resp.metadata["cognition"]["job_id"])
    worker.process_job(job)
    before = effects(restarted)
    worker.process_job(restarted.cognition_jobs.get(job.id))  # a crash/retry of the same job
    send(restarted)
    assert effects(restarted) == before and len(g2.requests) == 1 and len(w2.requests) == 1


# -- 17: concurrency --------------------------------------------------------------------------


def test_17_concurrent_duplicates_converge_on_one_turn(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    calls = spy_answers(core, monkeypatch)
    real = core.handle

    def slow(request):
        time.sleep(0.3)  # both requests are in flight together
        return real(request)

    monkeypatch.setattr(core, "handle", slow)
    out: list[Any] = []
    threads = [threading.Thread(target=lambda: out.append(send(core))) for _ in range(3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    ids = {r.metadata["turn"]["assistant_message_id"] for r, _ in out}
    thread_ids = {t["id"] for _, t in out}
    assert len(out) == 3 and len(ids) == 1 and len(thread_ids) == 1
    assert counts(core, thread_ids.pop()) == (1, 1) and len(calls) == 1 and jobs(core) == 1
    assert sorted(r.metadata["turn"]["replayed"] for r, _ in out) == [False, True, True]


def test_concurrent_enqueue_is_atomic(tmp_path):
    core, *_ = core_at(tmp_path)
    kw = dict(run_id="run_x", thread_id="t", workspace_id=WORKSPACE, universe_id="u", user_text="a",
              assistant_text="b")
    got: list[str] = []
    ths = [threading.Thread(target=lambda: got.append(core.cognition_jobs.enqueue(**kw).id)) for _ in range(8)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    assert len(set(got)) == 1 and jobs(core) == 1


# -- 19, 20: attachments, vision, citations ---------------------------------------------------


def test_19_20_image_turn_replay_sends_nothing_and_keeps_its_receipts(tmp_path, monkeypatch):
    fake = FakeVision()
    core = isolated_core(tmp_path, vision=fake)
    real = core.router.generate_request

    def citing(request, **kw):  # an answer that cites the image's OCR
        resp = real(request, **kw)
        resp.text = "圖上寫著「範例文字 42」[S1]。"
        return resp

    monkeypatch.setattr(core.router, "generate_request", citing)
    rec = up(core.attachments, image(), "shot.png")
    req = SaiRequest(input="這張圖寫了什麼？", metadata={"attachments": [rec.summary()],
                                                  "vision_consent": core.attachments.vision.eligible()})
    first, thread = core.chat(req, async_cognition=True, client_turn_id=KEY, attachment_records=[rec])
    assert len(fake.calls) == 1
    again, _ = core.chat(req, async_cognition=True, client_turn_id=KEY, attachment_records=[rec])
    assert len(fake.calls) == 1  # no second image egress, no second extraction
    for field in ("citations", "attachment_reads"):
        assert again.metadata[field] == first.metadata[field] and first.metadata[field]
    assert counts(core, thread["id"]) == (1, 1)
    assert core.attachments.resolve(rec.attachment_id, core.workspace_id).state == "REFERENCED"


def test_attachments_are_referenced_once_the_user_message_is_saved(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, b"notes", "n.txt")
    monkeypatch.setattr(core, "handle", lambda request: (_ for _ in ()).throw(RuntimeError("died")))
    with pytest.raises(RuntimeError):
        core.chat(SaiRequest(input="看", metadata={"attachments": [rec.summary()]}), async_cognition=True,
                  client_turn_id=KEY, attachment_records=[rec])
    # the saved user message points at it, so it must not expire under the retry
    assert core.attachments.resolve(rec.attachment_id, core.workspace_id).state == "REFERENCED"


# -- 21: scope --------------------------------------------------------------------------------


def test_21_keys_are_scoped_to_thread_and_workspace(tmp_path, monkeypatch):
    core, *_ = core_at(tmp_path)
    _, a = send(core)
    b = core.new_thread(title="other")
    other, _ = send(core, thread_id=b["id"])  # same key, another thread: another turn, no collision
    assert not other.metadata["turn"]["replayed"] and counts(core, b["id"]) == (1, 1)
    assert core.turn_status(KEY, a["id"])["thread_id"] == a["id"]
    assert core.turn_status(KEY, b["id"])["thread_id"] == b["id"]
    # the new-thread send is also reachable once its thread is known
    assert core.turn_status(KEY)["thread_id"] == a["id"]
    foreign, *_ = core_at(tmp_path)
    foreign.workspace_id = "workspace.someone-else"
    assert foreign.turn_status(KEY) is None and foreign.turn_status(KEY, a["id"]) is None
    with pytest.raises(KeyError):
        send(foreign, thread_id=a["id"])


def test_private_turn_fields_never_leave_the_runtime(tmp_path):
    core, *_ = core_at(tmp_path)
    _, thread = send(core)
    for m in core.get_thread(thread["id"])["messages"]:
        assert "turn_fingerprint" not in m["metadata"] and "post_turn_basis" not in m["metadata"]
    assert any(m["metadata"].get("client_turn_id") == KEY for m in core.get_thread(thread["id"])["messages"])


# -- 23 + HTTP wiring (in-memory socket, no TCP) ----------------------------------------------


class _Sock:
    def __init__(self, raw: bytes) -> None:
        self._in = io.BytesIO(raw)
        self.out = io.BytesIO()

    def makefile(self, mode: str, *args: Any, **kwargs: Any):
        return self._in if "r" in mode else self.out

    def sendall(self, data: bytes) -> None:
        self.out.write(data)

    def gettimeout(self) -> Optional[float]:
        return None

    def settimeout(self, value: Optional[float]) -> None:
        pass


def http(method: str, path: str, body: Optional[dict] = None) -> tuple[int, dict]:
    from sai.runtime import server as server_module

    payload = json.dumps(body).encode() if body is not None else b""
    head = (f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://localhost:5173\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n")
    sock = _Sock(head.encode() + payload)
    server_module.SaiRuntimeHandler(sock, ("127.0.0.1", 50000), None)
    raw = sock.out.getvalue()
    return int(raw.split(b" ", 2)[1]), json.loads(raw.split(b"\r\n\r\n", 1)[1] or b"{}")


@pytest.fixture
def served(tmp_path, monkeypatch):
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    return core


def test_23_http_lost_response_retry_returns_the_saved_answer(served, monkeypatch):
    calls = spy_answers(served, monkeypatch)
    body = {"input": TURN_TEXT, "client_turn_id": KEY}
    s1, r1 = http("POST", "/v1/chat", body)
    s2, r2 = http("POST", "/v1/chat", body)  # the first response "never arrived"
    assert s1 == s2 == 200 and len(calls) == 1
    assert r2["turn"]["replayed"] and r2["events"] == [] and r1["events"]
    assert r2["response"]["text"] == r1["response"]["text"]
    assert r2["turn"]["assistant_message_id"] == r1["turn"]["assistant_message_id"]
    s3, st = http("GET", f"/v1/turns/{KEY}")
    assert s3 == 200 and st["turn"]["state"] == turns.POST_TURN_PENDING
    assert "turn_fingerprint" not in json.dumps(st) and TURN_TEXT not in json.dumps(st)


def test_http_conflict_invalid_and_unknown(served):
    assert http("POST", "/v1/chat", {"input": TURN_TEXT, "client_turn_id": KEY})[0] == 200
    s, r = http("POST", "/v1/chat", {"input": "something else", "client_turn_id": KEY})
    assert s == 409 and r["error"] == "turn_idempotency_conflict"
    assert http("POST", "/v1/chat", {"input": TURN_TEXT, "client_turn_id": "bad key"})[0] == 400
    assert http("GET", "/v1/turns/ctid_unknown-0000")[0] == 404
    assert http("GET", "/v1/turns/..%2Fetc")[0] == 404
    assert http("GET", f"/v1/turns/{KEY}?thread_id=thr_nothere")[0] == 404


def test_http_enqueue_failure_is_200_with_partial_state(served, monkeypatch):
    real = _fail_enqueue(served, monkeypatch)
    s, r = http("POST", "/v1/chat", {"input": TURN_TEXT, "client_turn_id": KEY})
    assert s == 200 and r["ok"] and r["turn"]["state"] == turns.POST_TURN_FAILED
    assert "disk" not in json.dumps(r)  # no internal exception text
    monkeypatch.setattr(served.cognition_jobs, "enqueue", real)
    s, r = http("POST", "/v1/chat", {"input": TURN_TEXT, "client_turn_id": KEY})
    assert s == 200 and r["turn"]["post_turn_status"] == "queued" and jobs(served) == 1


# -- H: upload-level idempotency is NOT provided (v0.1 decision B) -----------------------------


def test_lost_upload_response_leaves_a_bounded_orphan_that_never_takes_the_real_one(tmp_path):
    """POST /v1/attachments has no key: a retried upload whose first response
    was lost makes a second record. Bounded: one blob (content-addressed), the
    quota counts it once, the unsent orphan expires after 24 h, and its expiry
    never removes the bytes the sent copy still uses."""
    from sai.attachments import AttachmentService
    from sai.attachments.models import EXPIRED, LIMITS, REFERENCED

    service = AttachmentService(root=tmp_path / "att")
    data = b"meeting notes, uploaded twice"
    orphan, sent = up(service, data, "n.txt", ws="ws"), up(service, data, "n.txt", ws="ws")
    assert orphan.attachment_id != sent.attachment_id and orphan.sha256 == sent.sha256
    assert service.lifecycle.live_blob_bytes() == len(data)
    service.mark_referenced([sent], "thr_1")
    service.lifecycle.run(now=time.time() + LIMITS.unreferenced_ttl_s + 60)
    assert service.store.records[orphan.attachment_id].state == EXPIRED
    assert service.store.records[sent.attachment_id].state == REFERENCED
    assert service.store.blob_path(sent.sha256).read_bytes() == data
