# Slice knowledge
Status: ISSUES
Files read: 32 (all of `sai/knowledge/`, 11,372 lines, in full). Callers outside the slice were read only around the call sites.

## Health
The append-only stores are sound: rows go through one locked writer, damaged rows are counted, and job and queue state recovers after a crash in all but the cases below. No finding here loses stored data. The biggest problem is that convenience reads do far too much work: `Library.page()` is used as an existence or hash check, claim and grant files are replayed whole on each call, and the archive export runs a full sync per imported source. Four state bugs are proven: a paid request resent after a crash, a job left waiting, a budget period reset after one day, and duplicate personal notes on a retry. Five files sit at 983-999 lines, just under the 1000-line cap, and two show code squeezed onto one line to stay there.

Measurement note: timings come from synthetic data in a temp folder, or from a temp copy of `data/` that has since been deleted. The machine was shared with other reviewers, so treat them as ratios, not absolutes. No provider was called. The proof scripts are in the scratchpad: `kn_bugs.py`, `kn_bench.py`, `kn_b2.py`, `kn_b3.py` and `pt/test_kn_org.py`. `kn_b3.py` needs a fresh copy of `data/` under `<scratchpad>/root` to run again.

## Findings (ranked, at most 15)

### F1 An organise request cut off by a crash is sent again by itself
- severity: high
- kind: bug
- evidence: sai/knowledge/auto_growth.py `_take_queue` (~692), `_organize_rows` (~764), `_ask` (~785; `mark_asked` only after the call returns); the organise pass is due again at each start (:170)
- problem: On restart the interrupted organise item becomes `uncertain`, but its sources are never marked asked. The new worker queues a fresh organise run with the same sources and sends them again. This breaks the `_organize` docstring and ADR-134 point 11 (a send whose outcome is unknown is never repeated by itself), and the person pays twice.
- proof: proven (`pt/test_kn_org.py`: one source, provider raises SystemExit during the organise call, new AutoGrowth on the same folder, drain. The provider was asked for the same source id twice; expected once.)
- change: write the batch's `source_ids` into the `send` row in `reserve`. In `_take_queue`, for an interrupted ORGANIZE item, call `library_reorg.mark_asked` with the source ids of its unsettled send before setting UNCERTAIN. Keep the proof as a regression test.
- blast radius: `reserve`, `_Guard`, `_take_queue`; tests/knowledge/test_auto_growth.py, test_sai681_organize_places_unplaced.py. The formal model in `.claude/skills/verify-library-jobs-send-once` covers LibraryJobs only, not this path.
- size: S

### F2 A library job can stay PENDING because the worker loses its wakeup
- severity: high
- kind: bug
- evidence: sai/knowledge/library_jobs.py:972-988 (`start`, `_loop`)
- problem: `_loop` reads the job list, finds nothing, then clears `_wake`. If `create()` and `start()` run between the read and the clear, `start` sees a live thread and returns, the clear erases the signal, and the thread exits after 5 s. The job waits until something calls `start()` again (listing jobs does). A second, smaller window lies between the wait timing out and the thread ending.
- proof: proven (`kn_bugs.py`, pausing the worker between read and clear: after 7 s `state PENDING thread alive False`)
- change: clear `_wake` before reading the jobs. Decide to exit under `_lock`: if `_wake` is not set, set `self._thread = None` and return. `start()` then either signals a thread that will look again or starts a new one.
- blast radius: this file only; add one test to tests/knowledge/test_library_jobs.py
- size: S

### F3 `Library.page()` is used to read a hash or check existence
- severity: high
- kind: perf
- evidence: sai/knowledge/library_jobs.py:262 (each granted source), `_covered_rows` (~769, each batch); `Library.page` at library.py:522; the cheap `Library.content_hash` already exists at library.py:515. Same pattern outside the slice: sai/runtime/essence.py:712,714 (twice in a row for one source),774,852; refine.py:526,586,633,939; understand.py:736,895,925; server.py:285; routes/library.py:44,287
- problem: `page()` builds the whole page (region index, conversations, grown concepts, text). The two slice callers use only `content_hash`; several outside callers use only the hash, the title or existence.
- proof: proven (copy of the real library, 40 sources: `page` 765 ms, `content_hash` 42 ms. Synthetic, 120 sources: 0.69 s against 0.07 s. Both returned equal hashes on the 5 sources compared.)
- change: use `content_hash()` in library_jobs.py. Add a small `Library.head(source_id) -> {id, title, content_hash} | None` with the same visibility rule as `page()`, and move the outside callers that need no more than that. Check each caller's use of the page first; I did not trace every one.
- blast radius: the callers above; test fakes that supply only `page()`
- size: S in the slice, M with the outside callers

### F4 Import with the archive folder on does a full export sync per file
- severity: high
- kind: perf
- evidence: sai/knowledge/library.py:155 (`_publish_archive`), `add` (~190), `on_staged`, `on_promoted`; sai/knowledge/ingestion/collection.py:735 (call inside the inventory loop, service lock held); archive_export.py:306-328 (`request_sync`, `_drain`)
- problem: each staged or promoted source runs `ArchiveExport.sync()` synchronously, and each sync plans every source. Import cost grows with the square of the file count while the collection lock is held.
- proof: proven (`kn_bench.py`: 50, 100 and 200 files ran 50, 100 and 200 full plans. Inventory with export off / on: 6.5/8.8 s, 8.8/18.1 s, 19.3/50.0 s, so the extra cost is 2.3, 9.3 and 30.7 s.)
- change: call the existing debounced `request_sync()` from `_publish_archive`. `_drain` skips when regions did not change, so give it a dirty flag that `add`, rename and withdraw set. Keep `sync()` for the explicit export action. Decide whether withdraw stays synchronous, because the exported copy would otherwise remain for the debounce time.
- blast radius: tests/knowledge/test_archive_export.py, test_archive_export_ledger_read.py and test_sai681 (they assert files right after a change and will need a flush)
- size: M

### F5 A standing grant's 30-day budget resets after one day
- severity: medium
- kind: bug
- evidence: sai/knowledge/standing_grant.py:14, 177-198; sai/knowledge/retrieval_grant.py:39 (same constant); callers auto_growth.py:556-565
- problem: `RENEW_WITHIN` is 29 days, so a 30-day grant renews on day 1 and `period_started_at` becomes that moment. The first period lasts one day, so up to twice the token or money cap can be spent in the first 31 days. Later periods are 30 days. ADR-134 point 3 applies the cap per 30-day period. A grant given for one hour also renews at once, to 30 days and one hour.
- proof: proven for the dates (`kn_bugs.py`: grant from 2026-12-01 renewed on days 1, 31 and 61, with period starts 12-02, 01-01 and 01-31; `should_renew` is True for a 1-hour grant at its start). That the cap can be spent twice is inferred from `used_tokens` counting from `period_started_at`.
- change: separate the two ideas. Extending the expiry may stay early, but the usage period should advance only at `period_start + 30 days`. Do not auto-renew a grant whose given lifetime was under 30 days. Apply the same rule in `retrieval_grant.refresh`.
- blast radius: tests/knowledge/test_sai675_standing_grant.py and test_sai680_loopback_retrieval.py:50, which asserts that a grant renewed on day 2 has zero use. That test records the present behavior as intended for the free loopback grant, so check the ADR wording before changing that half.
- size: S

### F6 Retrying a failed collection confirm creates duplicate personal notes
- severity: medium
- kind: bug
- evidence: sai/knowledge/ingestion/collection.py:847-870 (`confirm`)
- problem: Personal Context rows are created one by one, and the collection state is saved once at the end. If item k fails, the ids of the earlier rows are lost and a retry creates those rows again.
- proof: proven (`kn_bugs.py`: files a and b both routed personal, the second create raises OSError, confirm called again. Created rows: `['a', 'a', 'b']`; expected `['a', 'b']`.)
- change: skip items that already have `personal_context_id`, and save the state after each create. A kill between create and save can still duplicate one row; a lookup on the `collection_id` + `collection_path` metadata would close that too.
- blast radius: this function; one test in tests/knowledge/test_intake_collection.py
- size: S

### F7 Every claim read or write replays the whole claims file
- severity: medium
- kind: perf
- evidence: sai/knowledge/claims.py:336 (`_load`), mutations at ~700, 740, 790, 847 (each loads twice); loops over it in claim_check.py:147-153, contradictions.py:130-137, sai/runtime/essence.py:785
- problem: each call re-parses and re-validates every operation with pydantic. Loops that write one claim at a time therefore cost claims times file size.
- proof: proven for the cost (`kn_b2.py`, synthetic: `_load` 5, 59 and 309 ms at 100, 400 and 1000 proposals; one `propose` 56, 130 and 491 ms). The real file has 40 operations today, so this is growth risk, not a present delay.
- change: keep the folded `_State` in the store, keyed by file size and mtime, and apply only appended rows. `for_library` returns a new store per call, so the cache must live on the library or in a module map by path. Return copies or treat the state as read-only.
- blast radius: ClaimStore internals; tests/knowledge/test_claim_*.py, test_contradictions.py
- size: M

### F8 Contradiction search compares every claim with every other after each essence
- severity: medium
- kind: perf
- evidence: sai/knowledge/contradictions.py:56-72 (`_pairs`), :96 (`record_local`), :121 (`to_ask`); called from sai/runtime/essence.py:790
- problem: the double loop runs over all claims in both directions, although one essence run adds only a few claims.
- proof: proven for the growth (`kn_b2.py`: 10, 315 and 6878 ms at 100, 400 and 1000 claims). The synthetic claims share most of their words, which is close to the worst case.
- change: build a word-to-claim index and compare only claims that share a word, computing each overlap once per pair. Confirm that `_overlap` is 0 with no shared word, so results stay the same. `record_local` could also take the ids of the new claims.
- blast radius: tests/knowledge/test_contradictions.py
- size: S

### F9 Archive export holds every new original in memory
- severity: medium
- kind: perf
- evidence: sai/knowledge/archive_export.py:745-763 (`_Original.data`), :330 (`zip_bytes`); sai/runtime/routes/library.py:75
- problem: `_Original` caches the bytes it reads and the plan keeps every `_Original` until the sync ends, so a first export needs memory equal to the whole library. The zip download is also built fully in memory.
- proof: proven for the sync (`kn_b3.py`: 20 files of 5 MB left 100 MB held); inferred for the zip
- change: do not cache bytes for a `Path` original; copy the file in chunks and hash while copying. Write the zip to a temporary file and stream it.
- blast radius: archive_export tests, the zip route
- size: M

### F10 Each activation re-parses every knowledge file with the slow YAML loader
- severity: medium
- kind: perf
- evidence: sai/knowledge/workspace_store.py:455 (`reload`), :313 (`_load_existing`); loader.py:20; callers sai/runtime/routes/collections.py:73, gdrive.py:66,82, knowledge.py:282
- problem: `reload()` parses every bundle to pick up the few that were just promoted, using pure-Python `yaml.safe_load`.
- proof: proven (`kn_b2.py`, real store read in place, 78 bundles: 447 ms per warm reload; under the profiler 0.71 of 0.87 s was YAML. `kn_bench.py`: 300 bundles reload in 8.0 s. Parsing the synthetic YAML text: 0.63 s safe_load, 0.07 s CSafeLoader.)
- change: use `yaml.CSafeLoader` when present, then keep parsed bundles by (path, size, mtime) so only changed files are read. In the 300-bundle run YAML was a small part of the 8.0 s, so profile the rest before claiming a gain there.
- blast radius: loader.py, workspace_store.py; tests/knowledge/test_knowledge_ingestion.py, test_merge_durability.py
- size: S for the loader, M with the cache

### F11 Inventory rewrites the whole collection state after each file, under one lock
- severity: medium
- kind: perf
- evidence: sai/knowledge/ingestion/collection.py:485-544, save at ~537-540
- problem: the state JSON holds every item and is rewritten after each staged one, so bytes written grow with the square of the file count (up to 5000 files). The service-wide lock is held throughout, so other collection calls wait.
- proof: inferred (not separated from staging cost, which was about 80-130 ms a file in `kn_bench.py`)
- change: append finished items to a per-collection JSONL progress file and fold it into the state at the end or on recovery, keeping the promise that a kill loses at most the file in progress. Use a lock per collection.
- blast radius: collection recovery and tests/knowledge/test_intake_collection.py
- size: M

### F12 Grants have two folds with different rules, and neither is cached
- severity: medium
- kind: duplicate
- evidence: sai/knowledge/library_jobs.py:102-123 (`_lay`) and :464-475 (`get_grant` falls back between them); standing_grant.py:30-63 (`fold_rows`); auto_growth.py:205-235 (`grant`, `used_tokens`); library_reorg.py:224-238 (its own partial reader of jobs.jsonl)
- problem: `grants.jsonl` is folded by two functions: only one applies `patch` rows and only the other makes a revoke win in any order. Every `AutoGrowth.grant()` call also re-reads the file.
- proof: proven for the reads (`kn_b3.py`: one `auto_growth.status()` read grants.jsonl 3 times; the real file is 659 KB). The rule difference is from reading; I found no wrong result from it.
- change: one `GrantStore` with a single fold (patch, renewed, revoke) cached by file size and mtime, used by LibraryJobs, AutoGrowth and the retrieval grant. LibraryReorg asks LibraryJobs instead of parsing jobs.jsonl. Compute `used_tokens` from the queue that is already cached.
- blast radius: library_jobs, auto_growth, retrieval_grant, library_reorg and their tests; rerun the verify-library-jobs-send-once check
- size: M

### F13 Accepting a region group repeats whole-library work per source
- severity: medium
- kind: perf
- evidence: sai/knowledge/library_reorg.py:729-755 (`accept_group`); library.py:348 (`move_to_region`)
- problem: each source in the group rebuilds the region index and publishes the archive. The method also takes no lock, so two accepts of the same group can overlap.
- proof: inferred
- change: compute the index once, place all sources with archive publishing deferred, then publish once. Hold the reorg lock for the whole accept. F4 removes most of the export cost by itself.
- blast radius: tests/knowledge/test_library_reorg.py, test_sai681
- size: S

### F14 Five files at the 1000-line cap, with other modules using Library's private methods
- severity: medium
- kind: structure
- evidence: library_jobs.py 999, library.py 998, ingestion/collection.py 987, claims.py 986, auto_growth.py 985 lines. Squeezed code: library.py:835 and library_jobs.py:362 hold several source lines joined into one with wide gaps. `_find_source`, `_visible`, `_current_map`, `_lineage_index`, `_text`, `_rows` and `_catalog` are used by claims, archive_export, auto_growth, library_reorg, contradictions and sai/runtime (essence.py:772,783, standing_runs)
- problem: no room is left for the fixes above, and Library's internals act as an undeclared public API.
- proof: proven (line counts); inferred for the design judgment
- change: split by responsibility, moving code unchanged. library_jobs.py: the retrieval grant part (:322-462) into retrieval_grant.py. library.py: lineage index (:571-665) and staged-source reader (:809-899) into their own modules. claims.py: models, store, and the Personal Context adapter (:875-980). auto_growth.py: `_Queue` and `_Guard`. collection.py: triage and zip expansion. Give the shared Library methods public names. Land the splits before F1, F2, F6 and F12.
- blast radius: imports across sai/runtime and tests; tests that patch module attributes; tests/slop_baseline.json
- size: L

### F15 Unused code
- severity: medium
- kind: dead
- evidence: no reference in tracked files beyond the definition: `TEMPORARY` standing_grant.py:27, `normalization_meta` ingestion/normalize.py:32, `segmentation_meta` ingestion/segment.py:119, `LibraryReorg._provider` library_reorg.py:341. Used only by tests: `get_segments_for_bundle` workspace_store.py:447, `suggest_merges` :494, `get_concept` :484, `same_concept` concept_key.py:57, `_Queue.used` auto_growth.py:118
- problem: these add reading cost, and their tests protect behavior the product does not have.
- proof: proven for the first eight names (`git grep -w` over all tracked files, `.jsonl` and LOG excluded; `suggest_merges` also appears in one old plan report). `_Queue.used` was checked by reading only. A search for `reorg._provider` calls found none.
- change: delete the first four. Delete the test-only ones with their tests, except where a test uses the helper to check something real: test_merge.py uses `get_concept` to inspect merge results and should read through a public query instead.
- blast radius: tests/knowledge/test_merge.py, test_concept_key.py, test_auto_growth.py:446, tests/test_audit_corr_001.py:259, test_audit_corr_001d.py:168
- size: S

## Not checked
- The full test suite was not run. One targeted proof test was run, and it fails as F1 describes.
- F11 and F13 were not measured. Concurrency between two runtime processes was not exercised.
- Read and judged acceptable: retrieval permit accounting, declared-size limits on zip import, the vector index's documented copy shortcut, and `.bak` handling in promote.
