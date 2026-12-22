# Slice runtime-documents
Status: ISSUES
Files read: 28 (all in full: 22 modules plus the 6 files of `self_portrait/`)

## Health
The model-facing rules are sound: consent is checked before a call, quotes and numbers are checked locally, stores are append-only, and workspace scoping is consistent. The single biggest problem is `refined.jsonl`. Each draft stores a full derived copy of its source, and every Library request parses the whole file again. In the Owner's data that is 17.7 MB for 45 sources and 0.5 to 1.1 s per read. The second problem is size and leftovers: `refine.py` is 1128 lines, `research.py` is 998, and about 850 lines of `understand.py` run a pipeline that no route has called since SAI-459.

Proof scripts: `C:\Users\Wade_TPE\AppData\Local\Temp\claude\s\005264309675\scratchpad\rdocs\proof.py`, `store.py`, `more.py`. They use a temporary `SAI_ROOT` and only read `data/`.

## Findings (ranked, at most 15)

### F1 Every Library request parses the whole refined.jsonl, and as-is drafts fill it with copies
- severity: high
- kind: perf
- evidence: `sai/runtime/refine.py:112-120` (`store_file`, `_rows`), `:803-849` (`saved`, `_saved`, `by_id`, `source_flags`, `_flags`), `:968-1000` (`_as_is_result`), `:1034-1083` (`_keep_clear_sources`, `add_region_counts`); callers `sai/runtime/routes/library.py:127` (GET /v1/library), `:205` (GET /v1/library/sources), `sai/knowledge/auto_growth.py:325, 609, 906`, `sai/knowledge/library.py:271` (`saved` once per id in a loop)
- problem: Nothing is cached, so the list and tree routes parse every full draft to get four small flags. `_flags` also scans all results once per source, which is quadratic. An as-is draft is built from the source with no model, yet its body and references are stored whole, and again on each pipeline change.
- proof: proven. The real file has 95 rows and 17.7 MB: 88 results for 45 sources, 86 of them `as_is`, 13.8 MB in `references`. One read took 1116 ms alone, `source_flags` 453 ms, `saved` for one source 664 ms. `_flags` on synthetic rows: 500 sources 16 ms, 1000 in 99 ms, 2000 in 464 ms.
- change: Step 1: keep one in-process index per store path, keyed on file size and mtime, holding the latest result, `newer_failed` and tombstone state per source plus an id map. `saved`, `by_id`, `source_flags` and `add_region_counts` read it. Return copies, since callers may change the dict. Step 2: store an as-is draft as a marker row (id, content hash, pipeline, at) and build its body from the segments when the page is opened.
- blast radius: step 1 stays inside `refine.py`. Step 2 also touches `by_id` for a source whose segments changed (today the old text still shows, marked stale; decide whether to keep that), `scripts/ui_fixtures.py:424-433`, `scripts/refine_eval.py:334`, `tests/knowledge/test_refined_as_is.py`, `test_refined_documents.py`, `test_auto_growth.py`, `test_library_delete.py`.
- size: M

### F2 A link with an invalid port fails the whole chat turn
- severity: high
- kind: bug
- evidence: `sai/runtime/read_now.py:261-277` (`parts.port` at 271 is outside the `try`), `:489-512` (`read`, "Never raises"), `:522-527`; callers `sai/runtime/turn_reading.py:46` (no guard), `sai/runtime/research_service.py:185, 504`; `sai/runtime/turn_service.py:301-324`
- problem: `check_url` correctly answers INVALID_URL, then building the failure record calls `redact_url`, which raises ValueError. The handler in `read` calls `redact_url` again, so the error escapes. In a chat turn it reaches the catch-all, which returns status "error" with empty text.
- proof: proven for `read`. `ReadNowService().read("https://example.com:99999/a")` raised `ValueError: Port out of range 0-65535`, and `find_urls` accepts that link. The effect on the turn is inferred from the code path.
- change: In `redact_url`, read `parts.port` inside the existing `try`. On ValueError keep the host and drop the port, so the record still names the site.
- blast radius: every `redact_url` caller, none of which relies on the raise. Add one test: `read` on this link returns FAILED with INVALID_URL.
- size: S

### F3 The letter loses all confirmed context behind 20 newer guesses
- severity: high
- kind: bug
- evidence: `sai/runtime/letter.py:159-164`, `:289-292`; `sai/runtime/personal_context.py:325-334`; callers `sai/runtime/routes/daily.py:45`, `sai/runtime/district.py:64`, `scripts/data_compat_fixtures.py:108`
- problem: `list_active(limit=20)` takes the 20 newest active items, then `shapes_answers` removes the unconfirmed ones. Twenty newer guesses hide every confirmed item from the daily letter and hide the person's goals in `district.py`.
- proof: proven. One CONFIRMED goal plus 20 newer CANDIDATE items gave `confirmed_context(...) == []`, while `shapes_answers(goal)` is True.
- change: Filter first, then cut: read all active items (as `list_all` does, filtered on status), keep those that shape answers, sort by `updated_at` and take `MAX_CONTEXT`. Only raising the limit moves the fault to 200 items.
- blast radius: the letter prompt and the district goals. Add one test to `tests/test_daily_letter.py` beside line 154.
- size: S

### F4 Cancelling a research run can overwrite its finished state
- severity: high
- kind: bug
- evidence: `sai/runtime/research.py:309-316` (`request_cancel`: `get` then `save`, no lock across them), `:318-320`
- problem: If the worker saves its terminal row between the cancel's read and write, the stale row is appended last and wins. The run shows as open until a restart, which then marks it FAILED with RUNTIME_RESTART.
- proof: proven with a forced interleave: a COMPLETED save placed between `get` and `save` left the final state FETCHING. How often it happens live was not measured.
- change: Hold the store lock over read, check and append. The lock at `research.py:252` is a plain `Lock` and `save` (274) takes it, so split out `_save_locked`. A save after the cancel already keeps `cancellation_requested_at` (278-279).
- blast radius: `ResearchStore` only; `tests/test_living_004b*.py` cover cancel. Add the interleave as a test.
- size: S

### F5 The long-document understanding pipeline has no product caller
- severity: high
- kind: dead
- evidence: `sai/runtime/understand.py` (965 lines): `parse_window` 231, `apply_consolidation` 383, `_NameFinder` 454, `candidate_pairs` 528, `apply_pairs` 589, `_call` 673, `extract` 695, `_extract` 726, `saved` 881, `_resupport` 906, `preview` 923, `respond` 938; `docs/source/spec/long_document_understanding.yaml` (`routes: "None. SAI-459 deleted..."`)
- problem: The routes were deleted because no screen called them, and `refine.py` now does the job. What the product still uses is about 100 lines: `windows`, `WINDOW_CHARS`, `PURPOSE`, `thinking_off`, `resolved_model`, `support_models`, `scope`, `_digest`, `_field`, `_now`.
- proof: proven by a whole-repo grep. `extract`, `saved`, `preview`, `respond` and `candidate_pairs` are referenced only by `scripts/eval_long_documents.py` and tests.
- change: Move the live helpers to a small module such as `sai/runtime/doc_windows.py`, repoint the imports, then delete the rest, the eval script and its gold fixture. Remove `support.apply` and `support.counts`: `understand.py:838-849, 911-913` is their only non-test use. In `understand_numbers.py`, delete `numbers_agree` (no caller), `quantities` and `grouped` (tests only). `missing` is also tests only, but many number-rule tests go through it, so keep it unless those tests are rewritten. Keep the rest of that file: `support.py` and `refine.py` use it.
- blast radius: imports in `refine.py:41, 518, 533, 565, 639`, `sai/cognition/growth_engine.py:318`, `sai/knowledge/claim_check.py:32, 55, 126`, `sai/knowledge/auto_growth.py:359`, `scripts/refine_eval.py:330`, `scripts/eval_support.py:94-108`; `test_long_document_understanding.py`, `test_eval_long_documents.py`, `test_understand_round3` to `round13`, `tests/knowledge/test_lib_ideal_004_support.py:133-135`; the spec file and ADR-088 wording. The round tests also hold number-reading cases that `support.py` depends on. Move those before deleting. Tell the Owner, because the spec still lists this as implemented.
- size: L

### F6 Three model-reply parsers reject answers the shared parser reads
- severity: high
- kind: bug
- evidence: `sai/runtime/librarian.py:65-80`, `sai/runtime/letter.py:103-110`, `sai/runtime/self_portrait/reply.py:47-62`; also `sai/runtime/research.py:420-435` (`_json_objects`); shared version `sai/model_json.py:64`; portrait cooldown `sai/runtime/self_portrait/schema.py:39, 53`, `service.py:263, 396`
- problem: `sai.model_json` exists to read JSON answers one way, but these keep private regex or whole-text parsing. A usable reply is dropped when the model adds a note or `<think>` text. For the portrait that also starts a one-hour cooldown.
- proof: proven. For `{"related":[],"none":true}` followed by `Note: {none} fits.`, and for the same object after a `<think>` block, librarian gave None, letter raised ValueError and the portrait gave None; `first_object` read both. The portrait also fails on `Here is the JSON:` before the object.
- change: Replace the three bodies with `first_object` (or `only_object` where a second object must be refused), keeping each caller's error type. Leave `research._json_objects` alone unless its verdict rules are checked: it reads several objects on purpose and fails closed.
- blast radius: tests that feed malformed replies in `tests/test_daily_letter.py`, `tests/test_self_portrait.py` and the librarian tests. Compare strictness case by case; an earlier parser merge in this repo loosened strict callers.
- size: S

### F7 refine.py is 1128 lines and holds four jobs
- severity: medium
- kind: structure
- evidence: `sai/runtime/refine.py:1-1128`; `tests/big_file_lines.json:2` (allowance 1128); the two result builders at `:729-771` and `:968-1000`
- problem: Storage, body assembly, the clear-structure gate and the consented run share one file, over the 1000-line cap on a frozen allowance. Two builders write nearly the same 30-key result separately, including a `carried` field that is always empty and that no UI code reads.
- proof: proven by the line count, the baseline entry and a grep for `carried`.
- change: Split into `refine_store.py` (rows, index, saved, by_id, flags, delete, region counts; lands with F1), `refine_body.py` (key points, sections, blocks, `_assemble`, one `new_result(...)` used by both builders) and `refine.py` (preview, respond, extract, as-is marking). Delete `carried` and `counts.carried`, then remove the `big_file_lines.json` entry.
- blast radius: `routes/library.py`, `auto_growth.py`, `standing_runs.py`, `library.py`, `scripts/refine_eval.py`, `scripts/ui_fixtures.py` (uses `_new_id`, `_now`, `_append`), entries in `tests/code_rules_baseline.json`, and the tests listed in F1. Do F1 and F5 first.
- size: L

### F8 A partial forced rerun replaces a complete draft
- severity: medium
- kind: bug
- evidence: `sai/runtime/refine.py:807-821` (`_saved`), `:728`
- problem: Any newer result with a body wins. If a forced rerun of a complete draft loses one window to a timeout, the reader then sees the document with a part missing, although the complete draft is still in the file.
- proof: proven at the function: a complete result followed by a `partial: True` one for the same content hash returns the partial one. No test states that this is intended.
- change: In `_saved`, keep a complete result over a later partial one with the same `content_hash`, and report the partial run through `newer_failed`. A complete result for an older hash is still replaced.
- blast radius: `saved`, `source_flags`, region counts, `auto_growth.py:906`, and the page message for `newer_failed`. The F1 index must carry the same rule.
- size: S

### F9 research.py is at the cap, and two classes are named ResearchService
- severity: medium
- kind: structure
- evidence: `sai/runtime/research.py` (998 lines; store 246-335, prompts and plan or verdict parsing 337-530, ledger 533-790, coordinator 850-990, `ResearchService` 993); `sai/runtime/research_service.py:24` (`ResearchService`); core holds both as `core.research` and `core.research_service`
- problem: The next change to `research.py` cannot add three lines. The two same-named classes are easy to confuse: the one at 993 is a small holder of the store.
- proof: proven by line count and grep.
- change: Move to `research_store.py` (ResearchStore, `new_run`), `research_text.py` (zh and en wording, footer, early answer) and `research_ledger.py` (evaluate, assess, `ledger_block`), leaving queries and the coordinator. Drop the class at 993 and give core the store directly, or rename it.
- blast radius: `core.py:17, 117, 185`, `core_wiring.py:16, 85, 229`, `research_service.py`, about 18 test files that import `sai.runtime.research`.
- size: L

### F10 Discovery suggests sources the answer already used
- severity: medium
- kind: bug
- evidence: `sai/runtime/discovery.py:24-62` (`hints`), `:142-173` (`collect`); caller `sai/runtime/turn_finalize.py:333-341`; shown in `ui/src/features/sai-home/chat/UsedLine.tsx:59-63`
- problem: Only the winning region is excluded. A source the answer used from another region comes back as a discovery, and an unplaced source is suggested with an empty region name. `collect` also reads all bundles, candidates and Library sources on every finished turn, even with no basis, and its `question` parameter is unused.
- proof: proven for `hints`: with an answer that used a, b (region X) and c (region Y), it returned c, and also unplaced source u with domain `''`. The per-turn cost is inferred.
- change: Skip catalogue rows whose id is among the hits, or that have no region. Return `[]` at the top of `collect` when `basis` is empty. Drop `question` from `collect` and `safe_collect`.
- blast radius: `turn_finalize.py:339`, `tests/runtime/test_discovery.py`, `tests/test_sai_541_data_io_errors.py:223`.
- size: S

### F11 A short essence can leave sources out without naming them
- severity: medium
- kind: bug
- evidence: `sai/runtime/essence.py:462-526` (`for subset, limit, budgets in packs`), `:722-726`; compare `sai/runtime/essence_batches.py:145-149`
- problem: With at most 8 sources, a retry on a smaller pack drops some of them. The result then has `unread: []` and `partial: False`; only `truncated` is set. The batch path lists the same case as `not_sent`. In the same loop `pack_refused` is always True after the inner loop, so `if not pack_refused: break` never runs.
- proof: inferred from the code.
- change: In `respond`, after `synthesize`, add `_unread(src, "not_sent")` for each source not in `result["used"]` and set `partial`, sharing one helper with `essence_batches`. Delete `pack_refused`.
- blast radius: `RegionScreen.tsx:137` already shows `unread`; `tests/knowledge/test_essence.py`.
- size: S

### F12 Search permission is worked out several times
- severity: medium
- kind: duplicate
- evidence: `sai/runtime/research_service.py:217-234` (`search_status`), `:269-274` (`_search_available`), `:286-287` and `:299-302` (the same reason ladder), `:308` (`search_adapter.provider` with no None check, while 223 and 274 allow None); acquire, record and emit block at `:180-213` and `:478-523`
- problem: Four copies of the rule that decides whether text may leave the machine can drift apart. The ladders already differ in how they end.
- proof: proven by reading. A None adapter does not occur with the default wiring (`core_wiring.py:234` builds one), so line 308 is an inconsistency rather than a live crash.
- change: One `_search_refusal() -> str | None` that returns the first failing reason. `search_status`, `_search_available`, `set_standing_consent` and `_search_gate` use it. Then move the shared acquire block into one `_acquire_one(...)`.
- blast radius: `tests/test_living_004c_search.py`, `test_living_004c_privacy.py`, `test_living_004c_tavily.py`. Keep the order of the reasons, since the UI shows them.
- size: M
