# Slice runtime-http-turns
Status: ISSUES
Files read: 45 (every file in the slice; `routes/__init__.py` is empty). None skipped.

Proof scripts, all on a temp `SAI_ROOT`, no real model, no write to `data/`:
`C:/Users/Wade_TPE/AppData/Local/Temp/claude/s/005264309675/scratchpad/rht/{prove,e2e,scope,perf}.py`. Run from the repo root with the global Python 3.10.

## Health
The transport layer (`http_transport.py`, `http_input.py`) is careful and well tested, the stores share one append seam, and `tests/runtime/test_http_contract_snapshot.py` pins the routes, so restructuring here is unusually safe. The biggest problem is that one turn's state and one turn's work each exist twice. The model's session is process-wide mutable state (`core.session`, `core.active_thread_id`, `core._sessions`) next to the durable transcript it is copied from. The post-turn passes are written once inline and once in the worker, and the copies have drifted. Four of the bugs below (F1, F2, F4, F5) come from such pairs. No file in this slice is near the 1000-line cap (largest: `support.py`, 613); the SaiCore split did leave a pass-through facade (F9).

## Findings (ranked)

### F1 A concurrent turn can answer with another conversation's context
- severity: high
- kind: bug
- evidence: `sai/runtime/thread_service.py:37-56` (sets `core.session`), `:149-173` (transcript append and `mark_referenced` run before `core.handle`), `sai/runtime/turn_service.py:32` (`owning_session = self.core.session`), `thread_service.py:406-407` (`/open` swaps it too)
- problem: The session is chosen in `_run_turn`, stored on the shared core, and read back in `_handle_turn` after a file append. The server is threaded, so a chat or `/open` on thread B in that gap makes thread A's turn use B's session: B's text goes into A's prompt, and A's turn is appended to B's session. F01 fixed only the late half of this race (`tests/test_audit_corr_001.py:88`).
- proof: proven (`prove.py` P1: thread A holds "ALPHA one"; "ALPHA two" is sent to A while "BRAVO two" runs in B. The session given to the assembler for "ALPHA two" was `['BRAVO one', ..., 'BRAVO two', ...]`). The gap was held open in the test; in use it lasts one append, so it needs two tabs, or a switch of conversation right after a send.
- change: Build the session per turn from the transcript and pass it explicitly: `session = session_from(conversations.list_messages(thread, limit=max_turns))`, taken before the user message is appended (on resume, without that message), then `core.handle(request, session=session)` -> `_handle_turn(request, session)`. Delete `_sync_session_to_thread`, `core._sessions` and `core.active_thread_id`; `open_thread` becomes `get_thread`. Keep `core.session` only as the default for direct `core.handle()` callers. Watch: today a failed turn is absent from the live session but present after a rebuild, with an empty assistant message, so the builder should skip pairs whose assistant `status` is `error`.
- blast radius: `core.py`, `core_wiring.py:355-358`, `turn_service.py`, `turn_finalize.py:279`; tests using `core.session` or `active_thread_id`: `test_audit_corr_001`, `test_phase2_conversation`, `test_mvp002`, `test_runtime002`, `test_context_portrait`, `test_knowledge_xlang_query_001`, `test_self_document_001`. `safe_status.conversation_turns` reads it. Tests that replace `core.handle` need the new argument.
- size: M

### F2 Reopening a conversation while it answers puts the question in the session twice
- severity: medium
- kind: bug
- evidence: `sai/runtime/thread_service.py:401-408`, `:46-54`; `sai/runtime/turn_finalize.py:279-281`
- problem: `/open` rebuilds the same session object in place from the transcript, which already holds the running turn's user message. `_finalize` then appends that message again. Later prompts carry the question twice and lose one older turn from the 12-message window.
- proof: proven (`prove.py` P2: session after the answer is `user first, assistant, user second, user second, assistant`)
- change: Fixed by F1's per-turn session. Add this case to F1's tests.
- blast radius: as F1
- size: S on top of F1

### F3 One failed append stops the cognition worker until restart
- severity: high
- kind: bug
- evidence: `sai/runtime/cognition_worker.py:87-92` (no handler in the loop), `:126-135` and `:149-167` (store writes outside, or inside, the `except` branch); `sai/runtime/cognition_job.py:193-204` (raises `PersistenceError`), `:288-367` (every `mark_*` mutates the shared job before the write)
- problem: A single `OSError` on `jobs.jsonl` (disk full, a Windows sharing violation) escapes `_run_loop` and ends the thread. Growth, world routing, domain formation and the portrait tick then stop with no message while chat keeps queueing jobs. The job also reads RUNNING in memory although that write failed, so `/v1/cognition/jobs` reports work nobody is doing.
- proof: proven (`prove.py` P3: first append raises `OSError(13)`; output `thread died: PersistenceError`, `worker running: False job: RUNNING`)
- change: In `_run_loop`, catch `Exception` around `_process_next`, log it and wait one backoff. In the store, make `_save` build `dataclasses.replace(job, **changes)`, append it, then publish, the rule `ConversationStore` and `OutcomeStore` already follow (AUDIT-CORR-001 F04). The loop must also requeue a job left RUNNING by its own failure, because `_recover_stale_running` runs only in `start()`.
- blast radius: `process_job` relies on the returned job (it already does `... or job`); `tests/test_job_retry_timeout_001.py`, `tests/test_track_a_correctness.py`, `tests/test_world_001e2.py`
- size: M

### F4 The post-turn pipeline is written twice, and the live copy lost two behaviors
- severity: high
- kind: bug
- evidence: `sai/runtime/post_turn.py:50-129` (inline) and `sai/runtime/cognition_worker.py:169-234` (worker); the HTTP route always passes `async_cognition=True` (`routes/chat.py:264`, `:417`); the only non-test inline caller is `scripts/data_compat_fixtures.py:41`
- problem: Production uses only the worker copy. (a) It never calls `bind_call_scope`, so post-turn model calls are logged with no run id and are missing from `run_summary.model_calls`, the figure for what a turn cost. (b) It never calls `domain_formation.shadow_place`, so the ADR-074 shadow placement log gets no row from a chat turn (source growth still calls it, `domain_formation.py:255`). The inline copy, in turn, lacks the TRACK-A A2 and A4 fixes and the `GROWTH_*` events.
- proof: proven (`scope.py`: inline scope `run_id='run_…', stage='post_turn'`, shadow calls 1; async scope `run_id=None, stage=None`, shadow calls 0). The Owner's `data/usage/calls.jsonl` agrees: all 8 `personal_world_routing` rows have no run id.
- change: Keep one implementation, the worker's phases. Move `_run_phase` into `PostTurn` as `run_phase(job, phase)`, wrap it in `call_scope(run_id=job.run_id, stage="post_turn")`, and call `shadow_place` after formation. Make the synchronous mode enqueue the job and run `process_job` on it at once, then delete `_run_post_turn_cognition`. Before restoring shadow placement, confirm the Reflex experiment is still wanted; if not, delete the shadow path instead.
- blast radius: tests that use the inline default and read `metadata["growth"]`, `["world"]`, `["domain_formation"]` or `["growth_receipt"]`; `tests/test_world_route_provider_bind_001.py:140`, `tests/test_track_a_correctness.py:548`, and `run_post_turn_cognition` in `tests/runtime/test_core_public_surface.py`. The two lost behaviors alone are an S fix if the merge waits.
- size: M

### F5 The streamed answer skips the outward path filter
- severity: high
- kind: bug
- evidence: `sai/runtime/turn_stream.py:166-181` (`encode_event` calls `json.dumps` directly), `sai/runtime/routes/chat.py:236-237`, `:275`; compare `sai/runtime/http_transport.py:435-441` and the jobs stream `routes/chat.py:41`
- problem: `outward()` is documented as "applied once, at the HTTP serialization boundary" so a local file path never leaves in a URL field, old stored records included. Answer and error events of a streamed chat, the transport the UI uses, do not pass through it.
- proof: proven (`e2e.py`: a stored answer whose citation `url` is `C:\Users\me\private.pdf`, replayed by its `client_turn_id`. JSON gives `url: null`; stream gives the full path). New citations are already filtered in `citations.py:378`, so the known exposure is replayed older records and any future URL field.
- change: One `encode_json(payload, scrub=True) -> bytes` (`outward(scrub_secrets(...))`, then dumps) next to `outward`, used by `_json`, `_job_stream` and the answer and error events. Chunk events need no change.
- blast radius: `tests/test_sai_628_chat_stream.py`; add a stream case to `tests/test_sec_source_path_001.py`
- size: S

### F6 The two chat transports repeat the call and its errors, and an unlisted error ends the stream with no event
- severity: medium
- kind: bug
- evidence: `sai/runtime/routes/chat.py:260-284` and `:412-430`
- problem: The `core.chat` call and its three `except` branches exist twice. An exception outside that list gives JSON callers a 500 `internal_error`. Stream callers get status 200 and an empty body, which `ui/src/lib/runtimeApi/chat.ts` reports as a connection failure (status 0). An `OSError` raised inside `core.chat`, such as a failed `attachments.mark_referenced` save, is treated as the client leaving (`:278`), so it is not logged either.
- proof: proven for the first case (`e2e.py`, `RuntimeError` in the turn: stream `(200, '')`, JSON `(500, internal_error)`); inferred from the code for the `OSError` case
- change: `_run_chat(core, req, ...) -> (status, body)` holds the one try/except, including a logged `Exception` -> 500 `internal_error`. The JSON path sends the pair; the stream path sends `answer` for 200 and `fail(body)` otherwise. Move the request building (`:306-401`) into `_chat_request(data) -> SaiRequest`, so `_post` becomes a short dispatcher. The outer `except OSError` then covers only socket writes.
- blast radius: `test_sai_628_chat_stream`, `test_http_contract_snapshot`; check that `streamErrorStatus` in the UI maps `internal_error`
- size: M

### F7 Every job transition writes the whole turn again
- severity: medium
- kind: perf
- evidence: `sai/runtime/cognition_job.py:193-197`, `:284-286`; `sai/runtime/cognition_worker.py:135-167`
- problem: A successful job appends 6 rows, each with the full `user_text`, `assistant_text` and `knowledge_basis`. The file is parsed whole at start and never trimmed.
- proof: proven (read-only count over `data/cognition_jobs/jobs.jsonl`: 6 jobs, 36 rows, 249,514 bytes, of which 203,442 are turn payload; writing it once needs 33,907)
- change: Keep the payload in the enqueue row only. Later rows leave out those three fields, and `_load_existing` fills them from the job's earlier row. Old rows load unchanged. Add a format version and a test that today's rows still load, as AGENTS.md requires.
- blast radius: `cognition_job.py`, `tests/test_world_001e2.py`, `tests/test_job_retry_timeout_001.py`. Do it together with F3's `_save` change.
- size: S

### F8 Routing is hand-written path slicing in 13 modules, with route code in `server.py`
- severity: medium
- kind: structure
- evidence: `sai/runtime/server.py:135-250` (dispatch, plus special cases for gdrive, attachments, about-you PUT and erase DELETE), `:253-316` (four Library helpers); `routes/library.py:90-354` (one 265-line function, the same id check written 5 times), `routes/chat.py`, `routes/settings.py:56-316`, `routes/knowledge.py`, `routes/personal_context.py`; hooks called back through `h.srv` in `routes/library.py:276,280,347` and `routes/knowledge.py:97`; `_library_route` goes server -> handler method -> library (`server.py:215`, `routes/library.py:357-368`)
- problem: Each route repeats prefix and suffix slicing, id checks, `qs` unpacking, `PersistenceError` -> 500 and `forbidden_origin`. `http_transport._BODY_REQUIRED` is a second list of paths to keep in step. `claims.py:20,183` and `library.py:184` parse the query string again because `do_POST` drops it (`server.py:164`).
- proof: inferred
- change: A table of `(method, "/v1/library/sources/{id}/title", handler, flags)` with flags `ui_only` and `body_required`; one matcher decodes and checks `{id}`; one wrapper maps `PersistenceError` to 500. Start with `library.py`, then `chat`, `knowledge`, `settings`. Move `_alias_old_name`, `_alias_route`, `_alias_names` and `_knowledge_retriever` out of `server.py`; delete `_library_route` and `_BODY_REQUIRED`. Keep the 404 for unknown paths and the 501 for unsupported PUT.
- blast radius: the contract snapshot test pins status and key shape, but it finds routes by parsing the source (`ast`), so its route finder must learn the table; `tests/test_runtime_serve_ui_001.py` uses `_library_route`
- size: L (one module per commit)

### F9 SaiCore is a pass-through layer with its 46 options declared twice
- severity: medium
- kind: structure
- evidence: `sai/runtime/core.py:149-207` (signature, then `dict(locals())`), `sai/runtime/core_wiring.py:49-98` (same signature), `core.py:214-281` and `:342-465` (about 35 one-line forwarders), `sai/runtime/server.py:93-115` (14 `persist_*` flags, all True)
- problem: A new store needs edits in five places. The split services call each other through private core forwarders (`core._emit_event`, `core._finalize`, `core._read_now`, `core._turn_growth`), so a reader passes through two extra hops per call. Five flags appear in no test or script: `persist_reflex`, `persist_research`, `persist_narratives`, `persist_about_you`, `persist_portrait`.
- proof: inferred (counts from `git grep` over `tests` and `scripts`)
- change: Smallest useful step: replace the five unused flags with one `persist: bool = False` that is also the default of the other nine, and have `_build_core` pass `persist=True`. Then let `wire(core, options)` take one `CoreOptions` dataclass, so the list exists once. Then have services call each other directly and delete the private forwarders. Keep the public methods that `test_core_public_surface.py` pins.
- blast radius: 168 `SaiCore(` lines in tests and scripts keep working if the nine flags stay as overrides; tests that patch `core._x` need the new target
- size: M

### F10 The saved-answer fields are listed by hand in three places
- severity: medium
- kind: duplicate
- evidence: `sai/runtime/turn_finalize.py:355-386` (response metadata), `sai/runtime/thread_service.py:187-216` (saved message), `:293-306` (replay), with helpers `_KEPT_WHEN_SET`, `_about_you_used`, `_portrait_used`, `_shown_retrieval` imported across modules; job enqueue twice at `thread_service.py:234-243` and `:281-290`
- problem: A new answer field must be added in three places, or it disappears on reload or on a retry. Replay already differs from the first answer: it drops `provider`, `model`, `warnings` and `knowledge_basis`.
- proof: inferred
- change: One module, for example `turn_record.py`, with one field table and two functions: `saved_metadata(response, key, post_turn)` and `replayed_response(user, assistant)`. One `_enqueue(run_id, thread_id, user_text, assistant_text, basis, provider)` for both callers.
- blast radius: `test_runtime_durability_001`, `test_sai_628_chat_stream`
- size: M

### F11 Event numbers start again at 1 after a restart
- severity: medium
- kind: bug
- evidence: `sai/runtime/stream.py:175`, `:188-192` (`_seq` starts empty), `:81-82` (each run sorted by `sequence` on load)
- problem: Run ids reused across restarts, such as `job:refine:<source>` and `job:import:<collection>`, get duplicate sequence numbers. After the next start their events are out of order, so `get_events_for_run` and `run_summary` return a wrong history and last event. Chat runs are not affected, and `job_events` sorts by timestamp.
- proof: proven (`prove.py` P4: written `failed, failed2`, restart, `done`; loaded as `[(1, 'failed'), (1, 'done'), (2, 'failed2')]`)
- change: Seed from the store: `n = self._seq.get(run_id) or self.store.last_sequence(run_id)`. For rows already written, sort by `(timestamp, sequence)`; Python's stable sort keeps file order on ties.
- blast radius: `stream.py`, `tests/test_foundation_corr002.py`
- size: S

### F12 `/v1/status` starts a process and scans all history for fields nobody reads
- severity: medium
- kind: perf
- evidence: `sai/runtime/core.py:283-340`, `sai/runtime/run_ledger.py:100-138`; outside the slice `sai/models/providers/codex_cli.py:187-218` (runs `codex login status`, plus a Windows lookup)
- problem: `safe_status` says it never waits on a provider probe, but `configured()` of the Codex provider starts a subprocess on the first call and after its cache ends. It also computes integrity for every run ever stored. The consumers use much less: the desktop shell reads `ok` and `runtime_identity`, the verify script also reads `providers`, and the UI does not call the route.
- proof: proven (`perf.py`, 3,000 synthetic runs: first call 2,447 ms, of which 2,313 ms is the Codex check and 124 ms the store counts). The desktop shell gives each status request 3 s (`desktop/src-tauri/src/runtime.rs:14`), so a slow Codex check can fail its probe; that part is inferred.
- change: Read the Codex login state from its cache and refresh it in the background, as `cached_available` does. Drop `runtime_history`, `outcomes`, `conversations`, `personal_context` and `workspace_knowledge` from the response, or serve them only for `?detail=1`.
- blast radius: `tests/test_core_integrity_final_001.py:195-243`, `tests/test_core_workspace_read_isolation_001.py:251`, `tests/test_mvp002.py:270`, the contract snapshot
- size: S

### F13 Unused code
- severity: medium
- kind: dead
- evidence and references (`git grep` over `sai`, `ui`, `scripts`, `tests`, `desktop`, `.claude`, `.github`):
  - `sai/runtime/versions.py:139-164` `ensure_today_snapshot` and `history`: every `GET /v1/world/graph` reads the whole `world_snapshots.jsonl` and builds the graph a second time on the day's first call, but only `tests/knowledge/test_versions.py` reads the result. `docs/reports/2026-11-09-sai-345/benchmark.md` measured 233 to 318 ms per call on ten years of data. `_shape` stays (`district.py`).
  - `sai/runtime/stream.py:272-282` `integrity_summary`: no caller.
  - `sai/runtime/stream.py:268-270` `run_history_is_trustworthy` and `:416-444` `entity_is_active` (also exported from `sai/runtime/__init__.py`): tests only.
  - `sai/runtime/outcome.py:35-41` `OutcomeType`: used only for one default; the route accepts any string.
  - `sai/runtime/conversation.py:330` `newest_first`: no caller.
  - `sai/runtime/session.py:14`, `:31-40` `session_id` and `to_safe_dict`; `sai/runtime/schema.py:64` `context_refs`: no reader.
  - `sai/runtime/server.py:367-385`: a hand-kept endpoint list printed at start, already missing most routes.
- problem: Code to read and keep passing tests for, and in the snapshot case real work on each star-map load.
- proof: proven by the greps above
- change: Delete them with their tests. Ask the Owner once about the daily snapshots: they are an append-only record that cannot be rebuilt later, so if a history view is planned, keep the write and drop only the double build.
- blast radius: `tests/knowledge/test_versions.py`, `tests/test_runtime003.py`, `tests/test_foundation_corr002.py`, `tests/test_audit_corr_001.py`, `sai/runtime/__init__.py`; `scripts/cleanup_test_data.py` and `world_reset.py` use a separate `world_snapshots/` folder and are not affected
- size: S

### F14 Five hand-written copies of "send these bytes"
- severity: medium
- kind: duplicate
- evidence: `sai/runtime/routes/library.py:55-68` and `:75-87`, `sai/runtime/routes/personal_context.py:142-160`, `sai/runtime/routes/attachments.py:42-52`, `sai/runtime/routes/gdrive.py:165-177`; also `http_transport.py:143-153`
- problem: Each copy repeats the status, `nosniff`, cache, CSP, CORS, length and connection steps in the order keep-alive depends on. They already differ: the archive zip has no CSP. The image type table exists twice (`library.py:14`, `personal_context.py:17`).
- proof: inferred
- change: `RuntimeTransport._bytes(status, content_type, body, *, filename=None, inline=False, csp=..., cache=...)`, and one image type table.
- blast radius: `tests/runtime/test_http_contract_snapshot.py`, attachment preview and original-file tests
- size: S

## Suggested order
F3, F5 and F11 are small and independent. Then F1 with F2, F4, F7 (after F3), F6 with F10. F8 and F9 last, one module per commit.

## Checked and left alone
`support.py` is long but is one job (claim against quote checks); `integrity.py`, `data_compat.py`, `standing_runs.py`, `sync_call.py`, `publisher.py`, `http_input.py` and `ui_static.py` have no finding worth a change.
