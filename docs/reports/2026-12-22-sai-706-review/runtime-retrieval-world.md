# Slice runtime-retrieval-world
Status: ISSUES
Files read: 25 in full (sai/retrieval_server.py, 13 listed retrieval/context files, 4 world_*, 4 domain_*, district.py, local_dates.py, fence.py, safe_source.py, sai/runtime/__init__.py). No unowned file was left over under sai/runtime/ besides `__init__.py`. Also read for evidence: knowledge/workspace_store.py, knowledge/vector_index.py, jsonl_store.py, text_fold.py, and parts of versions.py, conversation.py, routes/knowledge.py, scripts/cleanup_test_data.py.

## Health
The slice is careful about scope, provenance and failure paths. The retrieval server and its installer are in good shape: no finding there. The biggest problem is lexical ranking. It folds and tokenizes the whole Library again for every question, which costs 2.3 to 3.0 s per chat turn and per search on a copy of the Owner's data (78 bundles, 10,089 passages). Second, the four world stores repeat the same persistence code, and domain formation accepts weaker evidence than its own policy states. No file here is near the 1000-line cap, so none was squeezed to fit.

All timings below: Python 3.10.9 on this machine, against a scratch copy of `data/`. Absolute times vary between runs; the ratios matter.

## Findings (ranked, at most 15)

### F1 Every question re-tokenizes the whole Library: about 3 s per chat turn
- severity: high
- kind: perf
- evidence: sai/runtime/knowledge_retriever.py:147-172 (`_score` tokenizes title + text, tokenizes title + names, folds the text again), :55-56, :548, :580-582; callers sai/runtime/context.py:529 and :548 (a query rewrite pays twice), sai/runtime/hybrid_retriever.py:195 (paid before hybrid even starts), sai/runtime/routes/knowledge.py:97-100 (`/v1/knowledge/search`, used by the global search dialog); sai/runtime/server.py:315 builds a new retriever per search request
- problem: Passage text changes only on activation or merge, yet every request recomputes token sets for all passages. Cost grows linearly with the Library.
- proof: proven. `rank()` on 10,089 candidates: 2853 ms and 3006 ms. cProfile: 4.75 of 4.90 s in `_score`, 7.1 M calls. With `_retrieval_tokens` and `fold_script` memoized: first call 2062 ms, next call 203 ms, and identical ids, scores and flags for 6 test questions.
- change: Keep the derived data with the passage. Add a `generation` counter to `WorkspaceKnowledgeStore`, bumped in `_load_existing` and at the end of `merge_concepts`. Cache, per (scope, generation), the candidate list with precomputed `tokens`, `name_tokens` and `folded_text` as frozensets/strings; `_score` then only intersects. Apply `withdrawn` and alias hits after the cache, because both change without a reload. Hold the cache on the store or on one retriever shared by core, and make `server._knowledge_retriever` return that one; a per-instance cache would never help search. Warm it after start and after a reload so the first question does not pay. A smaller first step is `lru_cache` on a frozenset-returning `_retrieval_tokens`, but it needs a size above 2 x the passage count.
- blast radius: knowledge_retriever.py, workspace_store.py, server.py:315, routes/knowledge.py:97-98 (it assigns `retriever.withdrawn`), tests that build a retriever and then activate a bundle. Add a test that activation, merge and withdrawal are visible to the next `rank()`.
- size: M

### F2 The tokenizer splits scripts one character at a time and scans for particles that are rarely there
- severity: medium
- kind: perf
- evidence: sai/runtime/lexical_bridge.py:41-49 (`_split_runs`: one regex match per character, string concatenation), :55-77 (`straddle_bigrams`: folds and sorts the four particles on every call, then tests each position)
- problem: This is the cold cost left after F1, and also what candidate_recall.py:109, library_search.py, essence.py, understand.py, support.py and attachments/reading.py pay on every call.
- proof: proven. Replacing `_split_runs` with `re.findall(r"[spaceless]+|[^spaceless]+", word)` and returning early from `straddle_bigrams` when no particle occurs: uncached `rank()` went from 2322/2569/2330 ms to 1402/1199/1073 ms. `tokenize` and `straddle_bigrams` output was equal for all 10,089 passages.
- change: Those two edits, with the folded particles and one compiled alternation computed once (lazily, as `_knowledge_seeking_re` does). In the same commit give candidate_recall.py:24 and query_rewrite.py:16 a public `spaceless_runs(text)` / `is_spaceless(ch)` instead of importing `_SPACELESS_SCRIPT`, `_WORD_RE`, `_split_runs`.
- blast radius: lexical_bridge.py, candidate_recall.py, query_rewrite.py; tests/test_sai_401_cjk_recall.py imports the private names (lines 177, 233).
- size: S

### F3 A hybrid turn rebuilds and re-hashes every passage, then searches in a Python loop
- severity: medium
- kind: perf
- evidence: sai/runtime/hybrid_retriever.py:258 (second `candidates()` after `rank()` built the same list), :261 (`_items` for all), :264 and :274 (`_sync` calls `index.sync` and `missing`, then `missing` runs again); sai/knowledge/vector_index.py:62-64 (`sha256` is a property, recomputed on every read), :184-188, :199, :240, :252-253; sai/runtime/context.py:564 (`with_subject` builds the candidates a third time on a source page)
- problem: One hybrid turn hashes every passage about five times and runs a pure-Python dot product over all rows, on top of F1. The Library already has 10,089 rows, half of the 20,000 where vector_index.py's own note says to move to numpy.
- proof: proven for the parts, at 1024 dimensions (the configured size) with synthetic vectors: `candidates()` 57 ms, `_items` 63 to 324 ms, no-op `sync` 116 ms, one `missing` 253 ms, `search` 631 ms. The copied data held no index.bin, so a whole hybrid turn was not timed.
- change: Build `IndexItem` once per F1 cache generation with the hash stored as a field, and pass the candidates that `rank()` used into `reranked()`. Compute `missing` once per turn. For search, use `numpy.frombuffer(...) @ q`: numpy is not a declared dependency today, so that needs an entry in pyproject.toml and constraints.txt. `math.sumprod` is the no-dependency option but needs Python 3.12.
- blast radius: hybrid_retriever.py, vector_index.py; tests/test_retrieval_hybrid_001.py and other callers of `IndexItem` and `KnowledgeRetriever.candidates`.
- size: M. Do it after F1.

### F4 The world graph and concept merges lose placements after 2,000
- severity: high
- kind: bug
- evidence: sai/runtime/domain_placement.py:309-319 (`list_all` default `limit=2000`; `for_knowledge` and `for_domain` filter that cut list); sai/runtime/world_graph.py:83 (no limit passed); sai/cognition/candidates.py:110 and sai/knowledge/workspace_store.py:784 (a merge copies `for_knowledge` rows). Every other caller passes `10**7`: library_reorg.py:640, primary_region.py:108, district.py:67, routes/knowledge.py:176, weekly.py:176
- problem: `list_all` keeps the 2,000 most recently updated rows. Past that, older placements leave the star map, and a concept the Owner detached drops out of `ever_placed`, so it can show in a derived region again. A merge silently drops the older placements of the concept it folds in. Sources get placements too, so an import fills this quickly.
- proof: proven. 2,001 placements, `for_knowledge` for the least recently updated one returned `[]`. Not reached today (84 placement rows on disk).
- change: Delete the `limit` parameter from `list_all` and the `10**7` / `10**6` arguments at all callers. Make `for_knowledge` filter `_current` directly. Delete `for_domain` (no caller, no test). While there, check `PersonalContextStore.list_active(limit=200)` at world_graph.py:63 and domain_formation.py:492, which has the same shape.
- blast radius: the callers above; tests/knowledge/test_library_reorg.py:174 and tests/test_region_reject_route.py:76 pass `limit`.
- size: S

### F5 One conversation can form a region, on one shared stopword or on its own echo
- severity: high
- kind: bug
- evidence: sai/runtime/domain_formation.py:488-510 (`_matching_self_ref`, `_matching_knowledge_ref`: any one shared `tokenize` token counts), :371-386 (`_qualifies` accepts one run plus that support); policy at :7-22 ("separate durable Self/Knowledge support") and :444 ("One shared word never joins")
- problem: `tokenize` keeps stopwords and yields overlapping bigrams, so unrelated text counts as support. The lookup also accepts an unconfirmed guess written from the same turn, so one observation is counted twice. Regions are capped at 8 (`MAX_DOMAINS`), so a false one takes a real slot.
- proof: proven, both cases. (1) Self item "Coffee: a cup of tea in the morning", signal "History of Rome" from one run: region formed, `supporting_self_refs` names the coffee item (shared token "of"). (2) INFERRED CANDIDATE item 「烘焙」 with `source_run_ids=["run1"]` and signal 「烘焙」 from the same run1: region formed with reason "one conversation observation combined with durable Self/Knowledge support".
- change: Match only when `core_tokens(label)` is non-empty and wholly contained in the item's `scoring_tokens`. For Self items also require `shapes_answers(item)` and at least one source run other than the signal's runs. Replace the two near-identical functions with one helper over (id, text) pairs. The strong-explicit rule (USER_NAMED plus PROJECT/GOAL/INTEREST in the same turn) stays as it is.
- blast radius: domain_formation.py; tests/test_world_001b.py, test_world_001c.py and test_world_001e2.py may rely on the loose match, so read each failing case against the policy before changing it.
- size: S

### F6 A passage with no room left is still sent and numbered as a source
- severity: medium
- kind: bug
- evidence: sai/runtime/knowledge_retriever.py:627-652 (`select` appends an item whose excerpt is empty or a piece of the marker); the guard exists in two other places, :315 (`lead`) and :516 (`with_subject.page` filters `if i.excerpt`)
- problem: When fewer characters remain than the next title needs, the title is cut and the excerpt is "". The item still takes an [S#] id, a place in `knowledge_used` and one of the 8 object slots, so the model can cite a source it saw no text of.
- proof: proven on the copied Library. Question 「運動後要補充什麼」, budget 1500: the last item is title 「目前自相矛盾的地」 (cut) with excerpt `''`. 1 of 30 runs (15 questions x 2 budgets).
- change: In `select`, stop when `remaining <= len(title) + len(_TRUNCATION_MARKER)` and the passage does not fit whole, unless the item is explicit. Then drop the filter in `page()`.
- blast radius: knowledge_retriever.py; tests/test_foundation_corr001.py budget tests (around line 229).
- size: S

### F7 "archive" is refused as a sensitive personal attribute
- severity: medium
- kind: bug
- evidence: sai/runtime/world_router.py:104-154 (`_SENSITIVE_KEYWORDS`, `looks_sensitive` tests plain substrings), :427, :446-448 (inferred item dropped), :462-470 (`sensitive` is passed to `may_admit`)
- problem: "hiv" is inside "archive" and "race" matches "race detector", "trace" and "embrace". An inferred item with such a word is dropped, and a declared one is passed to admission as sensitive.
- proof: proven. `looks_sensitive("Archive project notes")`, `("想整理 archive")` and `("Go race detector")` all return True.
- change: Match the ASCII keywords with word boundaries in one compiled pattern (`(?<![a-z])(?:hiv|race|...)(?![a-z])`) and keep substring matching for the Chinese ones. Word boundaries still flag "race condition"; replace "race" with phrases such as "my race" and "racial" if that matters.
- blast radius: world_router.py; the sensitive-item tests in tests/test_world_001a.py.
- size: S

### F8 A newer unconfirmed proposal hides the confirmed one with the same title
- severity: medium
- kind: bug
- evidence: sai/runtime/candidate_recall.py:89-119 (titles deduplicated in store order, before the sort at :140); sai/cognition/candidates.py:536-539 (`list` is newest first)
- problem: `CONFIRMED_PREFERENCE` is meant to make an accepted item win a tie, but the duplicate is removed before scores are compared. The prompt then calls the person's accepted view "NOT confirmed".
- proof: proven with a stub store holding a newer CANDIDATE and an older CONFIRMED item of the same title: only the CANDIDATE came back.
- change: Collect all, sort by score, then keep the first of each title.
- blast radius: candidate_recall.py; add one test.
- size: S

### F9 Four stores repeat the same append-only persistence code
- severity: medium
- kind: duplicate
- evidence: sai/runtime/personal_context.py:182-279, sai/runtime/domain_signal.py:125-203, sai/runtime/domain_candidate.py:170-262, sai/runtime/domain_placement.py:115-207 (each: `__init__`, `_dir`, `_file`, `file_path`, `is_persistent`, `raw_rows`, `reload_from_disk`, `_load_existing`, `_append_and_index`, `stats`). sai/runtime/cognition_job.py:169-193 has the same trio of methods and belongs to another slice.
- problem: About 90 lines, four times, and the copies have drifted. All four clear the index before loading, so a reader during a reload sees an empty store; only PersonalContextStore reports it (`_load_error`, `strict=True`). Only PersonalContextStore appends under `_write`. A fix in one does not reach the others.
- proof: inferred from reading; the drift is visible at personal_context.py:230-239 and :260 against the other three.
- change: Add `LatestRowStore[T]` beside `append_jsonl_line` in sai/jsonl_store.py (or sai/latest_row_store.py), given the file name, a row parser, a serializer and the error labels. It owns locks, load, append, `raw_rows`, `stats` and `on_change`. Load into new dicts and swap them in one step, and keep the failed-load error in the base so `strict` works for every store. The four classes keep only their domain methods. Row formats do not change.
- blast radius: the four modules, world_reset.py (`_hold_store_writes` reads `_write`), scripts/cleanup_test_data.py (calls `_append_and_index`), tests/test_core_append_integrity_001.py (lists source files by path), tests/test_pr5_regressions.py.
- size: L

### F10 World reset has no caller, and its state record still describes a UI
- severity: medium
- kind: dead
- evidence: sai/runtime/world_reset.py:263-293 (`preview`), :302-323, :427-534 (`reset`, `_reload_all`, `_hold_store_writes`, `_pause_worker`); sai/runtime/core_wiring.py:169 and :348, sai/runtime/core.py:46 and :107; docs/source/state/systems/personal-world-reset-recovery.json ("minimal danger-zone UI, restore is API-only"). Commit 2816fc70 (SAI-459) removed the routes.
- problem: Only tests call `reset()` and `preview()`. The live part is `snapshot`/`restore`, used by scripts/cleanup_test_data.py:364 and :390. The runtime still builds the service and hands it the worker.
- proof: proven by search: no `world_reset.` call in sai, scripts or ui/src except the `.worker` assignment.
- change: Owner decision first, because ADR-039 is in effect and calls this the safe way to restart the personal world. If it goes: delete `reset`, `preview`, `ResetPreview`, `ResetResult`, the worker pause and `core.world_reset`, keep a small snapshot/restore module (about 200 of 630 lines), and retire ADR-039 and the state part with `scripts/ctx.py retire`. If it stays: correct the state record. Note that `restore` replaces whole files, so it would also discard rows another Workspace wrote after the snapshot; `reset` keeps those rows.
- blast radius: core.py, core_wiring.py, personal_context.py:205-239, tests/test_world_001e1.py (358 lines), parts of test_track_a_correctness.py, test_about_you_330.py, test_pr5_regressions.py, test_sai_541_data_io_errors.py, test_audit_003.py.
- size: M

### F11 Explicit knowledge selection is a path nothing sends
- severity: medium
- kind: dead
- evidence: sai/runtime/context.py:524-525, :532-533, :540, :561-562; sai/runtime/knowledge_retriever.py:471-472, :542-577, `Ranked.explicit` (:116, :219, :590, :648); sai/runtime/hybrid_retriever.py:188-189, :212-213; sai/errors.py:11; sai/runtime/routes/knowledge.py:101
- problem: `selected_knowledge_ids` and `selected_knowledge_refs` appear only in context.py and two tests. The UI, scripts, desktop and SPEC parts never name them. The branch adds about 60 lines and a special case to every ranking function.
- proof: proven by search. The chat route forwards client metadata, so a hand-written API call could still use it.
- change: Delete the two metadata keys, both parameters, `Ranked.explicit`, `AmbiguousReferenceError` and the 400 branch in the search route. Do it before F1, since it shrinks what F1 changes.
- blast radius: tests/test_foundation_corr001.py:202-229, test_living_004r1.py:156, test_mvp003.py:161, test_retrieval_hybrid_001.py:282, :327 and :436, test_chat_knowledge_always_001.py:151.
- size: M

### F12 Unused domain governance and formation leftovers
- severity: medium
- kind: dead
- evidence: sai/runtime/domain_candidate.py:419-482 (`confirm`, `rename`, `set_display_name`), :290-314 (`include_rejected`, `was_rejected`), `SupportKind.DURABLE_*`; sai/runtime/domain_formation.py:277-320 (`_place_shared`: its one caller never passes `independence_keys` and always passes `explicit=False`), :62-65; sai/runtime/domain_signal.py:104-117 (`CANDIDATE_STATUS_NEEDS_SHELF`, `is_growth_candidate`, `candidate_status`); sai/runtime/citations.py:579-587 (`contains_internal_syntax`); sai/runtime/personal_context.py:669 (`include_inferred`)
- problem: No code in sai, scripts or ui/src calls these; only tests do. `confirm` also accepts a REJECTED domain and returns it CONFIRMED, against rule 5 ("rejection is permanent"), so it is a trap for the next caller.
- proof: proven by search. Also run: `reject(id)` then `confirm(id)` gave lifecycle CONFIRMED.
- change: Delete them with their tests, and fold `_place_shared` into its caller. Keep the row fields `aliases` and `display_name`: old rows carry them and library.py, library_reorg.py and primary_region.py read them. ADR-074 describes the display name, so check it before deleting `set_display_name`; if a rename is planned, keep that method and add the REJECTED guard.
- blast radius: tests/test_world_001a.py to test_world_001e2.py, test_region_reject_route.py:67, test_runtime_chat_001.py, test_knowledge_trust_001.py, test_foundation_corr001.py:84.
- size: M

### F13 Signals and regions normalize the same label differently
- severity: medium
- kind: bug
- evidence: sai/runtime/domain_signal.py:119-120 (lowercase and whitespace only) against sai/runtime/domain_candidate.py:47-52 (NFKC first); sai/runtime/domain_formation.py:454 compares signals with the second and then `record()` looks up with the first
- problem: A full-width and a half-width spelling are one region label but two signals, so repeated mentions never add up to the two observations a region needs.
- proof: proven. 「ＡＩ 工具」 from run r1 and 「AI 工具」 from run r2 gave two signals with `observed_count` 1 each, while `normalize_label` makes the labels equal.
- change: Move `normalize_label` to domain_signal.py (domain_candidate.py imports it from there) and delete `_normalize_label`. Lookup normalizes on read, so stored rows need no change; two old signals that now share a key stay as they are and the first one found grows.
- blast radius: domain_signal.py, domain_candidate.py; import sites of `normalize_label` can stay through a re-export or be updated.
- size: S

### F14 `ContextAssembler.assemble` does the whole turn in one 208-line method
- severity: medium
- kind: structure
- evidence: sai/runtime/context.py:481-689; prompt texts :35-250; language detection :179-232; `kn_catalog[idx] ... if idx < len(kn_catalog) else None` repeated at :665-668 though both lists always have the same length
- problem: Selection, retrieval with rewrite and page subject, file budgets, citation numbering, prompt order and the run record share one method. The module also holds 200 lines of prompt text and a shell-command detector.
- proof: inferred
- change: Move the prompt constants to `context_prompts.py` and `_written_in_latin` with its patterns to `message_language.py`. Extract `_retrieve(request) -> (items, retrieval, query_rewrite, found_by_rewrite)` from :519-570 and `_knowledge_basis(read_entries, file_entries, kn_items, kn_catalog)` from :636-677, using `zip`. `assemble` then reads as the ordered list of blocks. The prompt text must stay byte-identical.
- blast radius: tests that import `GROUNDING_*`, `LANGUAGE_LINE` or `_written_in_latin` from context.py.
- size: M

### F15 Opening the star map builds the same graph up to six times
- severity: medium
- kind: perf
- evidence: sai/runtime/district.py:54 and :56 (`unknowns` builds it again at sai/runtime/world_links.py:66), sai/runtime/world_links.py:22, sai/runtime/routes/knowledge.py:38-40 (`ensure_today_snapshot` builds one at versions.py:150 on the first read of a day, then the route builds another)
- problem: graph, links, unknowns and districts are four requests over the same projection, and each build copies and secret-scrubs every row. `districts` also groups all stored messages again through `unknowns`.
- proof: partly proven. One build with 2,000 synthetic placements took 305 ms, so six are about 1.8 s. The Owner's current graph is empty (3 ms), so nobody feels this today. Whether the UI requests all four on one open was not checked.
- change: Let `unknowns(core, graph=None)` take the graph that `districts` already built, and let `ensure_today_snapshot` return or accept one. Leave out caching between requests until a real map is slow.
- blast radius: district.py, world_links.py, versions.py, routes/knowledge.py.
- size: S

## Notes for other slices
- routes/knowledge.py:43-49: `/v1/world/links` and `/v1/world/unknowns` skip the `_ui_request_allowed()` check that `/v1/world/graph` and `/v1/world/districts` make. `unknowns` returns the person's questions. CORS still stops a foreign page from reading the answer, so this is an inconsistency, not a proven leak.
- The placement-copy function exists twice: sai/cognition/candidates.py:108 (`_copy_placements`) and sai/knowledge/workspace_store.py:782 (`_copy_concept_placements`).

## Suggested order
F4, F6, F7, F8, F13 (small, independent), then F5, then F11 before F1, then F2 and F3. F12 before F9, so the shared store does not carry dead methods.
