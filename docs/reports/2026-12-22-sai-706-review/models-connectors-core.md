# Slice models-connectors-core
Status: ISSUES
Files read: 83 (all in full: 70 under models, connectors, attachments, cognition, core, interfaces, plus 13 directly under `sai/`)

Proof scripts, all run with a temporary `SAI_ROOT` and no network: `proof_mc.py`, `proof3.py`, `proof4.py`, `proof_drive.py`, in the same folder as this report.

## Health
The base layer is sound. I found no correctness fault in `file_lock.py`, `jsonl_store.py` and `erase.py` for the single-process contract they state. `web/fetch.py` checks the address inside the socket connect, so a second DNS answer cannot redirect it. Provider settings, route health and attachment intake are careful. The weak spot is the seam between a provider's answer and the router: adapters can report a failure as `status="ok"`, Stop reaches only one of the adapter types, and two chain walkers apply different rules. The biggest single problem is F1, because the router then records the bad route as healthy and never falls back. No file in the slice is near the 1000-line cap (largest: `script_data.py`, 826).

## Findings (ranked, at most 15)

### F1 A provider error inside a stream is returned as a successful answer
- severity: high
- kind: bug
- evidence: `sai/models/providers/openai_compatible.py:372-433` (`_read_deltas`), `:331` (outer `except Exception`); `sai/models/routing_dispatch.py:354-356,410-413` (success path)
- problem: `_read_deltas` ignores `data: {"error": ...}` events and does not notice a stream that ends without `finish_reason` or `[DONE]`. Both return `status="ok"`. The router records a success, and with no text it does not try the next provider. A malformed event after tokens were sent returns an error without `streamed`, so the router can append a second model's answer to text the person already saw.
- proof: proven. `proof4.py`: groq streams `{"error":{"message":"Rate limit reached"}}`, cerebras is ready with "real answer". Result: `router: ok '' groq called: ['api.groq.com'] [('groq', 'SUCCESS')]`. `proof_mc.py stream`: token then EOF gives `('ok', None, None, "'Hello'", None, False, ...)`; token then `data: 5` gives `error UNKNOWN`, `metadata None`, after `Hello` was sent.
- change: In `_read_deltas`, skip non-dict events. On an `error` object, return `status="error"` with the code mapped the way `sai/models/errors.py` maps HTTP errors, and `streamed=bool(parts)`. When the loop ends with no `[DONE]`, no `finish_reason` and no stop, return the existing "stream ended early" NETWORK error, also when there is no text. Return `streamed=True` from any exception raised after the first token.
- blast radius: `routing_dispatch.generate_request` needs no change. Extend `tests/test_sai_628_chat_stream.py`. Check that local servers which omit `[DONE]` still send `finish_reason`.
- size: S

### F2 "C++", "C#" and "C" become one concept
- severity: high
- kind: bug
- evidence: `sai/cognition/candidates.py:95-98` (`claim_text_key`), `:505-521` (`_find_same_run_candidate`); `sai/cognition/capabilities.py:354,403,533-540` (`_slug`), `:257-260,396-399` (`_identity`); `sai/runtime/growth_service.py:22,477`
- problem: `concept_key` was fixed to keep `+` and `#` (`tests/knowledge/test_concept_key.py`, "Acceptance 2026-10-29: C++ and C were one key"). Two other identity functions still drop them. In one run the second concept is discarded. Across runs both rows get the payload id `concept.c`, so a relation between them is refused as a self-link and references by that id are ambiguous.
- proof: proven. Same run: `C++/C#: True concept.c concept.c aliases: []`, so C# is lost without an alias. Two runs: `separate rows True concept.c concept.c`, then `relation links 'cand_b9b4893259f0' to itself`.
- change: In `_find_same_run_candidate`, compare CONCEPT titles with `concept_key` and keep `claim_text_key` for the other kinds. In `_slug`, map `+` to `plus` and `#` to `sharp` before replacing other characters, so ids stay safe in paths and URLs. Do not change `claim_text_key` itself: `sai/knowledge/claims.py` and `sai/runtime/research_service.py` use it for claims.
- blast radius: only new ids for names with `+` or `#` change. Stored rows keep their ids. Tests: `tests/test_living_001.py`, `tests/test_living_003.py`, `tests/test_k003b_use_existing.py`; add a C++/C# case.
- size: S

### F3 Stop never reaches a Codex call, and a Codex timeout can overrun
- severity: high
- kind: bug
- evidence: `sai/models/routing_dispatch.py:321-324` (`should_stop` goes only to adapters with `supports_stream`); `sai/models/providers/codex_cli.py:349` (`cancel_event`), `:383-400` (`_wait`), `:207` (`login_state`), `:286-292` (the same fault already avoided); `sai/runtime/turn_service.py:236`
- problem: `CodexCliProvider` has working cancel code, but nothing in `sai/` passes `cancel_event`; only its test does. Pressing Stop therefore leaves the `codex` process running and using plan quota. Separately, `_wait` calls `proc.communicate()` without a timeout after `kill()`. If `codex` is an npm `.cmd`, the node grandchild keeps the pipes open and the timeout does not hold.
- proof: overrun proven: a `codex.cmd` that starts an 8 s process, called with `timeout=1.0s, returned after 8.3s`. Missing cancel proven by grep: `cancel_event` occurs only at `codex_cli.py:349` and `tests/test_codex_sub_adapter_001.py:104`. This machine resolves the desktop `.exe`, so the overrun applies to npm installs.
- change: Pass `should_stop` whenever the adapter accepts it (`_accepts_kwarg` or a `supports_stop` flag), separately from `on_chunk`. Replace `cancel_event` in the Codex adapter with `should_stop`, polled in `_wait`, and return `metadata={"stopped": True}`, which `turn_service` already reads. Write stdout and stderr to temporary files, as `_listed_rows` does, and end the whole process tree of the PID Sai started.
- blast radius: `tests/test_codex_sub_adapter_001.py` (cancel test and its `cancel_event` argument), `tests/test_sai_628_chat_stream.py`. A stopped call must not be recorded as a route failure.
- size: M

### F4 Removing a provider key leaves the provider running on its other keys
- severity: high
- kind: bug
- evidence: `sai/models/provider_keys.py:117-133` (`list_key_status`), `:359-372` (`remove_keys`); `sai/models/secrets.py:147-154` (`get_api_keys`); `sai/models/routing_config.py:195-200` (`KIMI_API_KEY`, `QWEN_API_KEY` fallbacks); `sai/runtime/routes/settings.py:301-313`
- problem: Remove deletes only the slot's main variable. `NAME_2` to `NAME_9` and the Kimi and Qwen fallback names stay, so Sai keeps sending text to a provider whose key status says "not configured".
- proof: proven. `.env.local` with `GROQ_API_KEY`, `GROQ_API_KEY_2` and `QWEN_API_KEY`; after `remove_keys(["groq", "qwen"])`: `groq status configured: False | adapter configured: True keys: 1`, and the same for qwen.
- change: Put the fallback names on `ProviderKeySlot` (`aliases=("KIMI_API_KEY",)`) and add one `slot_env_names(slot)` that lists every name. Use it in `routing_config`, `list_key_status`, `key_hint` and `remove_keys`.
- blast radius: `tests/test_provider_keys.py`, `tests/test_search_key_settings.py`. Response shape stays the same.
- size: S

### F5 Two chain walkers follow different rules, and one calls models known to refuse
- severity: high
- kind: bug
- evidence: `sai/models/provider_chain.py:238-306` (`walk`), `:317-395` (`walk_json`), `:457-462` (`library_call` orders the models that `walk` orders again); callers of `walk_json`: `sai/knowledge/auto_growth.py:802`, `sai/knowledge/library_jobs.py:896`, `sai/runtime/refine.py:571`
- problem: `walk` skips a model with a recorded refusal and tries a recently successful model first. `walk_json` does neither, so library naming, auto growth and refining repeat a call to a model already known to be used up. The call-and-record block is written out three times.
- proof: proven. Models `dead` (recorded QUOTA_EXHAUSTED), `unknown`, `good`: `walk calls ['good']`, `walk_json calls ['dead', 'unknown']`.
- change: Keep one walker, `walk(..., parse_fn=None, charge=None)`, with one `_call(model, request)` helper and the refusal check and ordering in one place. Delete `walk_json` and the extra ordering in `library_call`. While there, carry a typed error code instead of parsing it out of strings (`may_have_been_served`, `served_error_code`, `:145-199`, used only by `sai/runtime/cognition_worker.py`).
- blast radius: the three callers above plus `growth_engine.py:325`, `library_jobs.py:820`, `essence.py:391`, `support.py:564`, `world_router.py:405`, `scripts/eval_cross_region_links.py:407`. Tests: `test_lib_reorg_notjson_retry_001.py`, `test_job_retry_timeout_001.py`, `test_library_route_depleted_001.py`, `test_sai_582_lasting_refusals.py`, `test_essence_batches.py`. Grant charging (`charge`, `before`) must keep its exact order.
- size: M

### F6 Growth receipts count concepts that were not added
- severity: medium
- kind: bug
- evidence: `sai/cognition/capabilities.py:332-334` (`_record`), `:361-371`, also `:411-419,448-462,473-480`; `sai/cognition/candidates.py:255-284`; shown by `ui/src/features/home/GrowthReceipt.tsx:6`
- problem: `KnowledgeCandidateStore.append` can return a row that already exists. The plane still adds `concepts_added=1` and lists the old id as created, although its docstring says the delta comes from "writes that actually succeeded".
- proof: proven. Proposing "Pricing" in run 1 and "pricing" in run 2: `same row: True rows: 1 second run delta: 1 event ids: True`.
- change: In `_record`, note whether `stored.id == candidate.id`. If not, add no `*_added` count and no created id; for a concept, count `concepts_strengthened=1`.
- blast radius: `sai/runtime/cognition_worker.py:174,221-227` reads `created_ids` to form domains, so check that a reinforced concept still reaches domain placement if that is wanted. Tests: `test_living_001.py`, `test_living_003.py`, `test_living_003_live_003b.py`, `test_track_a_correctness.py`.
- size: S

### F7 Two JSON readers reject valid model answers
- severity: medium
- kind: bug
- evidence: `sai/cognition/growth_engine.py:682-686` (`parse_proposal`); `sai/attachments/vision.py:105-115` (`parse`), used at `:232`; shared reader `sai/model_json.py`
- problem: `parse_proposal` cuts out the first pair of triple backticks even when they are inside a JSON string. `vision.parse` takes everything from the first `{` to the last `}`. Both fail on usable output, after the tokens were spent. `model_json` says it is the one reader for every pipeline.
- proof: proven. A valid proposal whose description contains a fenced `print(1)` gives `GrowthError extractor did not return one usable JSON object`. A valid vision object followed by ` Note: {done}` gives `None`, and so does one after a `<think>` block with braces.
- change: Delete the fence regex; `only_object` already starts at the first `{`. Replace the body of `vision.parse` with `first_object(text)` plus the existing field mapping.
- blast radius: `tests/test_living_003.py`, `tests/test_model_json.py`, `tests/knowledge/test_intake_scanned_pdf_ocr.py`, `tests/test_runtime_chat_003*.py`.
- size: S

### F8 A Drive file imported in one workspace cannot be imported in another
- severity: medium
- kind: bug
- evidence: `sai/connectors/gdrive/adapter.py:89,137,149-151` (cache and "unchanged" check), `:178-184` (`imports` does filter by workspace); `sai/connectors/cache.py:113-131`; `sai/runtime/routes/gdrive.py` (`_activate` needs `staging_run_visible`)
- problem: The import ledger is keyed by file id only. A second workspace gets `UNCHANGED` with the first workspace's run id, stages nothing, and does not list the file.
- proof: proven. `workspace.a STAGED ingest-20261222-144245-57c454ab imports: 1`, then `workspace.b UNCHANGED` with the same run id and `imports: 0`.
- change: Treat a ledger whose `workspace_id` differs from the owner as absent, and store the ledger and text under the workspace id. Read the old flat ledger when its `workspace_id` matches. The YouTube adapter uses the same ledger and does not record a workspace at all, so fix it in `ConnectorCache` by passing the workspace in.
- blast radius: `YouTubeAdapter`, `sai/runtime/read_now.py:420-448` (`list_variants`), `tests/test_gdrive_connector.py`, `tests/test_living_002c.py`. Old ledger files must still load.
- size: M

### F9 Most of the routing configuration has no effect
- severity: high
- kind: structure
- evidence: `sai/models/routing_select.py:17-67` (`CAPABILITY_ROUTES`), `:144-192` (`route_model`), `:260-296` (`_fallback_chain`), `:326-332`; `sai/models/routing_status.py:142-147`; `config/models.yaml:213` (`routing_rules`), `:282` (`latency_preference`)
- problem: `_fallback_chain` calls `route_model` only to seed a list, adds every provider, then sorts all of it by the Owner's Settings order. Capability, latency, complexity and task rules cannot change the order for any enabled provider. The comment at `config/models.yaml:214` says a rule lists "which providers may serve it"; for `generate_request` that is not true either, because every provider joins the chain. `route_model` also probes providers in rules order, so a chat can wait for a `GET /models` to Groq (2 s timeout, 30 s cache) when the Owner's first provider is another one.
- proof: proven with the real `config/models.yaml`: `294 combinations -> 1 distinct chain(s)` across capability, latency, complexity and task, and `probed only to seed: ['groq']`.
- change: Build the chain directly: enabled providers in `_owner_sorted` order, filtered by privacy, then the fallback rule. Delete `route_model`, `CAPABILITY_ROUTES`, the `latency_requirement` and `complexity` parameters, and `latency_preference` and `routing_rules` in the config. First decide where rule membership matters: `active_answer_route` takes its candidate set from `routing_rules[task_type]`, and the library rule leaves out `local_openai_compatible`. Keep that as one explicit exclusion.
- blast radius: about 20 test files pass `routing_rules` or the two parameters, chiefly `tests/test_lib_routing_rule_001.py` (which asserts the unused orders), `test_model_chain_settings_001.py`, `test_codex_sub_adapter_001.py`, `test_audit_corr_001*.py`. ADR-102 already makes the Settings order the rule; `docs/handbook/reference/how-sai-works/model-router.md` is architect-owned.
- size: L

### F10 `generate_request` is one function of about 345 lines
- severity: medium
- kind: structure
- evidence: `sai/models/routing_dispatch.py:89-432`; special cases `:353-376`; repeated call-and-record in `:527-560` (`generate_vision`) and `sai/models/routing_status.py:59-83` (`check_route`)
- problem: Planning, skip records, deadline, listener events, the call, health records and metadata share one scope with nested closures. Library knowledge has leaked in: the `library_reorg_names` task name and a mutable `lost_calls` object passed through `request.metadata`.
- proof: inferred (read in full)
- change: Extract `_plan()` (chain and models), `_skip_record()`, and `_attempt(provider, model, request, kwargs) -> ModelResponse`, which makes the call, turns exceptions into a response, logs it and records health. Use `_attempt` in `generate_vision` and `check_route`. Replace the two special cases with one typed `health_policy` argument supplied by the library caller. Do this after F1, F3 and F9, which shrink it.
- blast radius: no public signature except the new argument; the callers are `sai/knowledge/library_reorg.py` and `library_jobs.py`. Existing router tests cover the behavior.
- size: M

### F11 Three HTTP adapters repeat the same plumbing
- severity: medium
- kind: duplicate
- evidence: `sai/models/providers/anthropic.py:38-90,175-207`; `sai/models/providers/openai.py:38-90,184-222`; `sai/models/providers/openai_compatible.py:206-255` against `:327-348`
- problem: The Anthropic and OpenAI adapters have the same constructor, key lookup, client, refusal checks, timeout parsing and exception mapping. `openai_compatible` has the mapping twice and writes out `_from_completion` a second time. `generate()` in both cloud adapters also falls back to 256 output tokens although `schema.DEFAULT_MAX_OUTPUT_TOKENS` exists. No current request in `sai/` omits `max_tokens`, so that one is latent.
- proof: inferred (read side by side; callers of `ModelRequest` checked by grep)
- change: Add `providers/_http.py` with an `HttpProvider` base: constructor, key and client methods, and `_send(fn)` that maps timeout, HTTP and unknown exceptions once. Each adapter keeps payload building and response parsing. Call `_from_completion` from the non-streaming path.
- blast radius: `tests/test_providers_runtime001.py`, `tests/test_runtime001v.py`, `tests/strict_modules.json`, `tests/code_rules_baseline.json`.
- size: M

### F12 Every concept or link write scans the whole candidate store
- severity: medium
- kind: perf
- evidence: `sai/cognition/candidates.py:310-367,505-521`; `sai/cognition/capabilities.py:245-260,272,295,386,396,440,472`
- problem: Each concept write computes `concept_key` for every stored title and alias. Each link write copies the store twice to build id maps. `limit=10_000` also hides older rows without a warning once the store passes that size.
- proof: proven, in memory: 500 rows, concept 6.6 ms and relation 1.8 ms; 2,000 rows, 25.7 and 21.1 ms; 5,000 rows, 61.8 and 62.8 ms per write. The real file has 500 lines today, so this is not yet felt.
- change: Keep two indexes in `KnowledgeCandidateStore`, updated in `_write_row` and `_load_existing`: `(owner, concept_key) -> ids` and `payload id -> candidate ids`. Read `_synonym_hit`, `_rejected_repeat`, `_known_object_ids` and `_identity` from them, and drop the 10,000 limit there.
- blast radius: internal to the two files. Tests: `test_concept_key.py`, `test_k003b_use_existing.py`, `test_merge.py`, `test_region_reject_route.py`.
- size: M

### F13 Two ledgers record the same model calls
- severity: medium
- kind: duplicate
- evidence: `sai/models/usage.py:62-121` (`UsageLedger`, `observed.jsonl`); `sai/models/call_log.py:76-133` (`CallLog`, `calls.jsonl`); `sai/models/provider_keys.py:229` (only reader of the usage summary); `sai/runtime/server.py:87,91`
- problem: A call is appended to both files. Both files load fully at start and stay in memory, and each Settings view walks every usage row. Current sizes: 2,750 and 238 rows.
- proof: inferred (read; sizes read from `data/usage/`)
- change: Make `CallLog` the only ledger. At start, fold `observed.jsonl` rows older than the first `calls.jsonl` row into per-model totals, and keep running totals in memory. Stop writing `observed.jsonl`, but keep its loader and a test that today's rows still count.
- blast radius: `routing.py:32,47`, `routing_state.py:35`, `server.py:87`, Settings usage tests, `tests/runtime/http_contract_snapshot.json` (the shape should not change).
- size: M

### F14 Unused providers, status maps and helpers
- severity: medium
- kind: dead
- evidence: listed under change; references checked with `git grep` over the whole repository
- problem: This code runs for nobody. `HermesProvider` answers "Prompt deferred in v0.1". The two status methods also report a wrong `active` provider, because they use the rules order from F9; the Settings page uses `control_view` instead.
- proof: proven by grep, with the remaining references named below
- change: Delete:
  - `sai/models/providers/hermes.py`, its branch in `routing_config.py:154-156` and its config block. Left: tests that only set `"hermes": {"enabled": False}`, `strict_modules.json`, `code_rules_baseline.json`.
  - `cloud_openai_compatible`: `routing_config.py:126-140`, `config/models.yaml:171`, `turn_finalize.py:28`. Left: names in `test_audit_corr_001b.py` and `001d.py`.
  - `RouterStatus.status` (no caller) and `provider_statuses` (`routing_status.py:192-234`; only `test_providers_runtime001.py:253` and `test_runtime001v.py:127`). Keep `smoke_check`: `scripts/check_models.py:60` uses it.
  - `TRANSIENT_ERRORS` (`schema.py:55`; only `test_runtime001v.py`).
  - `YtDlpTranscriptProvider` (`youtube/transcript.py:587-650`; no runner is ever supplied; only `test_living_002c.py` and `test_sai_542_silent_except.py`). Keep the `UNOFFICIAL_AUTO` enum value for stored rows.
  - `is_growth_event_record`, `title_leaks_internal_ref` and `GROWTH_EVENT_RECORD_KINDS` (`cognition/projection.py`; only `test_living_003_live_001.py`).
  - `EventBus._queue` and every `EventType` member that only tests publish; `sai/` publishes only `RUNTIME_EVENT` (`runtime/stream.py:221`).
  - `CognitivePlane.invoke` and its capability tables (`capabilities.py:198-233`): no production caller. `docs/source/spec/cognitive_plane.yaml` describes it, so the architect should confirm this one.
- blast radius: the tests named above. ADR-102 and `docs/source/state/models.json` mention the two providers.
- size: M

## Empty package folders
`sai/memory`, `sai/perception`, `sai/sandbox`, `sai/universes` and `sai/world` hold only untracked `__pycache__`; git tracks nothing in them. The same is true of `sai/core/{context_manager,interrupt_manager,learning_engine,memory_manager,orchestrator,permissions,universe_router}`, `sai/interfaces/{overlay,voice}`, `sai/connectors/{notebooklm,notion}` and `sai/models/{cloud,local,router}`. No code imports them. `tests/import_rules.json` (rule `deleted-legacy-modules-sai`) forbids importing the deleted modules and should stay. The other mentions are history (`LOG.jsonl`, reports, `docs/source/archive/scenes/`, `CURRENT_STATE.json`, state files that record the removal). `docs/handbook/reference/architecture/legacy.md:13` still names `sai/universes/` as a location; that file is architect-owned. The local folders can be deleted by hand; a commit cannot remove them.

## Noted, not ranked
- `sai/backup.py:157-190`: a file that vanishes between listing and reading aborts the backup and leaves `.zip.partial`. `:288-295`: no rollback if the second move of a restore fails. Inferred.
- `sai/attachments/reading.py` and `sai/cognition/growth_engine.py` import `sai.runtime` helpers, which inverts the layers. Move `fence` and similar helpers down when those files are next changed.
- `sai/connectors/web/script_data.py:28-32` states its own cost: up to 9 s per million characters, up to three reads under the collection lock. Not measured here.
