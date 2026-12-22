# Slice scripts-tests-desktop
Status: ISSUES
Files read: about 60 (all 32 scripts, 4 workflows, `config/`, `pyproject.toml`, `requirements.txt`, the desktop sources, `tests/conftest.py`, `tests/sandbox.py`, `tests/http_json.py`, `test_slop_ratchet.py`, `test_code_rules.py`, `test_agent_guard.py`)

Not read in full:
- `constraints.txt` (head only), `Cargo.lock`, `package-lock.json`, `tests/isolation.py` (first part).
- Test files. I ran an AST scan over all 338 tracked `tests/**/*.py` (duplicate bodies, helper names, missing `sai` imports, private-attribute access). For 18 of the 20 largest I read only the test names, for 15 others only the first 45 lines, and for the `understand_round*`, `lib_ideal*`, `mvp_a*`, `foundation*`, `answer_shape*` and `runtime_chat_001*` families the test names. No sampled body was read end to end, so the test findings are about patterns, not about whether individual assertions are right.

## Health
The gates are in good shape: a strong test sandbox (`tests/sandbox.py`), a ratchet for size and lint counts, and a small desktop shell with real lifecycle tests (no finding there). The biggest problem is that `scripts/` is an archive as much as a toolbox: about 3,500 lines are finished one-off experiments, still type-checked, linted and tested, and the live evaluation tools import each other through one 1,390-line file. Second, two safety checks can pass without having checked anything (F1, F2).

## Findings (ranked, at most 15)

### F1 The push guard misses common spellings of `git push`
- severity: high
- kind: bug
- evidence: `scripts/agent_guard.py:37` (`PUSH`), `:92` (`_code` replaces quoted text with `""`), `:139` (`_unticketed`)
- problem: `PUSH` only allows `-C <path>` between `git` and `push`, so any other global option hides the push from both rules (chained push, missing ticket). `HEAD` and `@` are compared with the word `main` and never resolved, and a quoted refspec is blanked before it is read.
- proof: proven. In a scratch repository on `main` with one commit that has no ticket, `agent_guard.py --check` said "allowed" for `git push origin HEAD`, `git --no-pager push origin main`, `git -c a=b push origin main`, `pytest -q; git --no-pager push origin main`, `git push origin "main"` and `git push origin "main:main"`. Plain `git push origin main` was blocked.
- change: let `PUSH` accept any global options (`(?:\s+-{1,2}\S+(?:\s+[^-\s]\S*)?)*?`), resolve a destination-less `HEAD` or `@` with `git branch --show-current`, and unquote simple words instead of blanking them when the segment is a git push. Keep the existing ALLOWED list green.
- blast radius: `tests/test_agent_guard.py` (add the six commands above to `PAST_MISTAKES` / `PUSHES_TO_MAIN`)
- size: S

### F2 `prose_check.py --diff` passes when git fails
- severity: medium
- kind: bug
- evidence: `scripts/prose_check.py:247-248` (`_git` ignores the exit code), `:256-272`
- problem: an unknown base gives an empty diff, so nothing is checked and the exit code is 0. AGENTS.md:46 uses this command as a pre-push gate. A clone or worktree without a local `main` gets a silent pass.
- proof: proven. `python scripts/prose_check.py --diff no-such-ref` printed nothing and exited 0.
- change: raise on a non-zero git exit in `_git`; in `--hook` mode keep returning 0 on that error so an edit is never blocked by git.
- blast radius: `tests/test_prose_style.py` (one new test)
- size: S

### F3 `purge_records.py` overwrites its only backup on the second run
- severity: high
- kind: bug
- evidence: `scripts/purge_records.py:109-113`
- problem: every confirmed run copies the store to the same `<name>.purge-backup`. The second purge replaces the original with the already purged file, so rows removed by the first run cannot be recovered. The tool deletes user records and has no other undo.
- proof: proven. In a scratch root, rows a, b, c; purge a, then purge b. The backup then held only b and c; a was gone.
- change: call `sai.backup.create_backup` before the first write (as a full, dated, verified archive), or at least use a timestamped backup name and refuse to overwrite. Reuse the write guard that `cleanup_test_data.py` has for `--root`.
- blast radius: `tests/test_purge_records_annotations.py`, `tests/test_scripts_runtime_guard.py`, docstring
- size: S

### F4 The library benchmark never measures conflicts for unplaced sources
- severity: medium
- kind: bug
- evidence: `scripts/library_benchmark.py:926-934` (`_shelves` is keyed by corpus document id), `:1012-1019` (`do_conflicts` sends those keys as `source_ids`), `:1035-1036` (`reachable`)
- problem: for sources without a region the essence call receives `["D001", "D002"]`, not `source.ingest.*`, so it cannot find them and conflict recall is reported too low. Also, `reachable` groups by region plus source folder, but the call is made per region, so that count is too low as well.
- proof: proven for the request (a fake runtime recorded `POST /v1/essence {'source_ids': ['D001', 'D002'], 'language': 'zh-TW'}`); the effect on recall and the `reachable` part are inferred.
- change: append `s["id"]` instead of the dictionary key; compare regions only in `reachable`. Past benchmark conflict numbers taken with unplaced sources should not be compared with new ones.
- blast radius: `tests/knowledge/test_library_benchmark.py`
- size: S

### F5 Eight finished one-off scripts (3,520 lines) and about 1,045 lines of their tests
- severity: high
- kind: dead
- evidence (whole-repo grep, leaving out `docs/reports`, `docs/source/archive`, `*.jsonl` and the lint baseline):

| Script | Lines | What still names it |
| --- | --- | --- |
| `scripts/eval_cross_region_links.py` | 902 | `eval_claims_links_retrieval.py`, own tests, `test_eval_scripts_default_provider.py` |
| `scripts/v1_5_acceptance_prep.py` | 731 | text in `spec/hybrid_retrieval.yaml` and one state file; no test; v1.5 is accepted |
| `scripts/eval_claims_links_retrieval.py` | 479 | `tests/test_sai_384_retrieval.py` only |
| `scripts/diag_runtime_net_001.py` | 445 | a docstring in `tests/test_runtime_net_001.py:3` |
| `scripts/refine_eval.py` | 413 | own tests, `test_eval_scripts_default_provider.py` |
| `scripts/import_sai_domain.py` | 272 | two state notes, own tests |
| `scripts/split_docs_source.py` | 170 | ADR-093 text; it refuses to run once the split exists |
| `scripts/library_benchmark_support.py` | 108 | fixture README, `tests/knowledge/test_library_benchmark.py` |

- problem: no workflow, hook, handbook page or live script runs them. `v1_5_acceptance_prep.py` also holds a hard-coded personal path and is fixed to Qwen, whose quota has expired, and `eval_claims_links_retrieval.py:39` reads its input out of `docs/reports/`.
- proof: inferred (static references; nobody was asked whether they run one by hand)
- change: delete the eight scripts with `test_sai_384_retrieval.py`, `test_eval_cross_region_links.py`, `test_refine_eval.py` and `test_import_sai_domain.py`. Keep `test_runtime_net_001.py` (it tests the server). Git history and the reports keep the results. If one is to stay, `refine_eval.py` is the likeliest candidate, since refined documents are current work.
- blast radius: `test_eval_scripts_default_provider.py`, `test_library_benchmark.py`, `tests/code_rules_baseline.json`, the spec, state and README lines above
- size: L (almost all deletion)
- keep: `check_models.py`, `ingest_knowledge.py`, `turn_cost.py`, `claims_check.py`, `reflex_agreement.py`, `eval_long_documents.py`, `cleanup_test_data.py`, `purge_records.py`, `backup_data.py`. They are manual tools with a current handbook, spec, roadmap or state entry.

### F6 `library_benchmark.py` is 1,390 lines and doubles as a library
- severity: medium
- kind: structure
- evidence: `scripts/library_benchmark.py` (corpus rendering 87-368, scoring 373-546, runtime driver 550-760, phases 766-1108, report 1137-1270); held above the cap in `tests/big_file_lines.json`; loaded by `library_retrieval_eval.py`, `run_evals.py`, and `eval_long_documents.py:59` through `importlib` with a path option
- problem: evaluation tools that need only the corpus or the scoring load the whole benchmark. It is the only script above the 1,000-line cap.
- proof: proven for the size and imports; inferred for the split
- change: make `scripts/evals/` with `corpus.py`, `scoring.py`, `runtime.py` (F7) and `report.py`; `library_benchmark.py` keeps the phases and the command line. Replace the `importlib` loader with a normal import. Do F5 first, which removes two of its users.
- blast radius: the three scripts above, `test_library_benchmark.py`, `test_chat_retrieval_eval.py`, `test_lib_ideal_004_support.py`, `test_library_search_005.py`, `test_sai394_region_formation_accuracy.py`, `test_sai408_organise_default_limits.py`, `test_sai_435_retrieval_service.py`, `big_file_lines.json`
- size: L

### F7 The isolated-root launcher is written four times, with different key handling
- severity: medium
- kind: duplicate (with one bug)
- evidence: `scripts/library_benchmark.py:675-717`, `scripts/eval_support.py:152-178`, `scripts/eval_long_documents.py:280-307`, `scripts/refine_eval.py:347-377`; related copies: the price table (`library_benchmark.py:52-64`, `eval_long_documents.py:46-53`)
- problem: two copies strip every variable that looks like a secret, the other two only `*_API_KEY`, so tokens such as `NOTION_TOKEN` reach the child process. `--env-file=PATH` (equals form) crashes `eval_support.py`.
- proof: proven for the crash (`ValueError '--env-file' is not in list`); the difference in key handling is read from the code
- change: one `scratch_env(root, env_file, key_names, codex)` and one `respawn(...)` in the shared runtime module of F6, with the strict filter; pass the parsed env file on instead of editing the argument list.
- blast radius: `tests/test_eval_scripts_default_provider.py`
- size: M

### F8 A test walks the whole repository twice to prove one file name is absent
- severity: medium
- kind: perf
- evidence: `tests/test_runtime_chat_001_1.py:64-66` (`test_i_have_adhd_skill_absent_from_repo`)
- problem: `ROOT.rglob` runs twice, through `node_modules`, `.git` and any worktrees under the root. The second pattern is a subset of the first, and the test protects nothing in the product.
- proof: proven. One `rglob('*adhd*')` from the repository root took 16.7 s here, so the test costs about 33 s of one worker.
- change: delete the test.
- blast radius: none
- size: S

### F9 Python tests assert the source text of UI files
- severity: medium
- kind: structure
- evidence: `tests/test_runtime_chat_001_1.py:21-29,69-87`, `test_audit_corr_001d.py:358-360`, `test_audit_corr_001e.py:19-20`, `test_living_004b.py:403-410`, `test_living_004b1.py:260,437,442`, `test_living_004c_search.py:547-549`, `test_living_004d_claim_candidate.py:162-163`, `test_living_004d_ui.py:42-78`, `test_realuse_corr_001.py:344-357`
- problem: they search `.tsx`, `.ts` and `.css` files for literal code (for example `role="button"` or a template string). A correct refactor of the home screen breaks them, and a broken screen can still pass. This will slow the UI slice of this review.
- proof: proven for the pattern (grep); I did not check which assertions already have a vitest or Playwright counterpart
- change: for each, delete it when vitest or e2e covers the behavior, otherwise move it to a vitest render test. Keep the ones that execute the TypeScript through node.
- blast radius: the nine files above, `ui/` tests
- size: M

### F10 LOG correction checking exists for two rows out of 1,020
- severity: medium
- kind: structure
- evidence: `scripts/verify_log_corrections.py` (248 lines, `DECLARATIONS` has one entry), `scripts/validate_docs.py:45-53`, `scripts/devlog.py:28,116-127` (mirror), `tests/fixtures/log_corrections_executions.jsonl` (1.0 MB), `tests/test_log_correction_chain.py` (233 lines)
- problem: only LOG rows 190 and 191 carry structured references. To keep verifying them, every validation run reads the log and a 1 MB mirror, `devlog.py` writes a second copy, and an overwritten local mirror fails `validate_docs` for reasons unrelated to the change at hand.
- proof: proven for the counts (scan of `LOG.jsonl`)
- change: drop the mirror, its fixture and the supersession graph. If history must stay tamper-evident, pin the SHA-256 of the first 191 LOG lines in one test.
- blast radius: `validate_docs.py`, `devlog.py`, `test_log_correction_chain.py`, `test_devlog_mirror.py`, ADR-093 and `docs_layout.yaml` text, `agent-reference.md`, `working-with-docs.md`, `.cursorindexingignore`, `.gitattributes`
- size: M

### F11 The same runtime fixtures are rebuilt across the test suite
- severity: medium
- kind: duplicate
- evidence: `ThreadingHTTPServer((` in 48 test files; `SaiCore(prefer_mock...` 105 times; `_core` defined in 26 files, `_router` in 20 (360 lines), `_concept` in 16, `_serve` in 10. Identical bodies: `_serve` x5 (`knowledge/test_claim_store_library.py`, `knowledge/test_library_delete.py`, `test_mvp_a_wave1_confirmed_inferred_self.py`, `test_mvp_a_wave1_read_now_intent.py`, `test_reset_context_workspace.py`), `_feed` x5, the `served`/`server` fixture x5 and x3
- problem: helpers live inside test files and other tests import them from there (for example `test_reset_context_workspace._serve`, `test_runtime_chat_003b.make_pdf`, `test_living_004r1.build_workspace`). Moving or deleting a test file breaks unrelated tests, and a change to the server start touches dozens of files.
- proof: proven (AST and grep counts; exact duplicate bodies total only 241 lines, so the gain is in coupling, not in size)
- change: add `tests/support/` with `server.py` (`serve(core)`, stopped in teardown), `cores.py`, `docs.py` (`make_pdf`, `scanned_pdf`) and `library.py` (`_setup`, `_drop`, `_region`, `_sid`). Move the already imported helpers first and convert other files only when they are touched.
- blast radius: test files only
- size: L (can land in steps)

### F12 Tests named after review rounds cover one subject in eleven files
- severity: medium
- kind: structure
- evidence: `tests/knowledge/test_understand_round3.py` to `test_understand_round13.py` (1,470 lines); `test_lib_ideal_002_retest.py`, `..._tester_edges.py`, `..._r3_independent.py` (618 lines); `test_answer_shape_307.py` and `..._307_fix.py`; `test_mvp_a_wave1_f_b1_*.py`
- problem: rounds 4 to 13 mostly test one rule, that different numbers never merge or support a claim, with overlapping tables: `test_claims_with_different_numbers_in_words_never_merge` (4), `..._different_counts_never_merge` (6), `..._any_different_number_never_merge` (7), `test_different_number_text_never_merges` (8, 11, 12). Blank-page numbering is tested in all three `lib_ideal_002` files. Nobody can tell where a new case belongs.
- proof: proven for the overlap in names; inferred for the overlap in cases (bodies not compared case by case)
- change: merge into `test_understand_numbers.py` (one parametrized table for merge, one for support), `test_understand_merge.py` and `test_understand_run.py`; fold the three `lib_ideal_002` files into `test_source_revisions.py` by subject. Move every case first, remove only exact duplicates.
- blast radius: test files, `conftest.py` `_QUICK_RELPATHS` if a listed file moves
- size: L

### F13 Tracked evidence nobody links: 185 images and 67 logs
- severity: medium
- kind: dead
- evidence: largest folders of unlinked images: `docs/reports/2026-11-13-sai-399` (3.1 MB), `2026-11-08-sai-329` (1.3 MB), `2026-11-13-sai-389` (1.2 MB), `docs/reports/assets/sai-430`, `sai-431`, `sai-432-1` to `-3` (4.2 MB), `2026-10-23-m2/m3/m4/m6a-screens` (3.5 MB). Logs: `2026-11-12-sai-403` (16), `2026-11-13-sai-409-cross-region-links-verified` (15), `2026-11-13-sai-421-g-confirmation` (8), `2026-11-13-sai-422-production-model-confirmation` (8), `2026-11-13-sai-384` (7), `2026-11-13-sai-422-rerun` (7), `2026-11-14-sai-422-429` (4), `2026-11-12-sai-392` (2). Unused UI assets: `ui/src/assets/hero.png`, `ui/src/assets/vite.svg`, `ui/public/favicon.svg`, `ui/public/icons.svg`
- problem: `docs/` is 51 MB, and about 18 MB of it is images whose file name appears in no tracked text file.
- proof: proven by file name (189 of 299 images; 4 of those are the UI assets above and 14 are Playwright baselines in `ui/e2e/__screenshots__`, which are used by computed name and must stay). A report may still point at a whole folder: the m2, m3, m4 and m6a folders and `uiux-fix-*` have state files that name some of them.
- change: delete the logs and the unlinked images in folders that no document names (sai-329, 389, 390, 397, 399, assets/sai-430 to 432); delete the four UI assets; add `docs/**/*.log` to `.gitignore`. This shrinks the checkout, not the git history.
- blast radius: none in code; check the reports by hand before deleting
- size: S
- other accidents: `.impeccable/` (4 tool working files, one with a truncated name `owledge-universe-...`; only two old reports mention the folder). No `*.stackdump` file is tracked. `data/` tracks only `.gitkeep` files, two test fixtures and one example.

### F14 Dependencies are declared twice and the Python versions disagree
- severity: medium
- kind: structure
- evidence: `requirements.txt`, `README.md:33`, `scripts/build_docs_bundle.py:96,190`, `pyproject.toml` (`requires-python >=3.11`, `mcp>=1.23,<2`), `.github/workflows/ci.yml:128-134,168-173` and `candidate-trace.yml` (install without `-c constraints.txt`)
- problem: README installs `requirements.txt`, which lacks `mcp`, so a new setup has no MCP server (`sai/interfaces/mcp/server.py:19`). `python` on this computer is 3.10.9, below the declared minimum, while CI uses 3.13, so `pip install -e .` would be refused locally. The ui, e2e and Windows jobs install newer library versions than the Python job tests.
- proof: proven for the missing line and the local version; inferred for the refusal
- change: delete `requirements.txt`; README says `pip install -e ".[dev]" -c constraints.txt`; the docs bundle reads `pyproject.toml`; add `-c constraints.txt` to every CI install. First move the Owner's `python` to 3.11 or later, because the desktop launcher runs plain `python`. Until then keep the 3.10 fallbacks (`tomli` in `test_code_rules.py:47-50`, the `Z` suffix in `verify_log_corrections.py`).
- blast radius: README, `test_dev_docs_portal_bundle.py`, the docs UI package list
- size: S

### F15 Settings in `config/sai.yaml` that nothing reads
- severity: medium
- kind: dead
- evidence: `config/sai.yaml`: `paths.*`, `runtime.guardian_mode`, all of `logging.*` including `redact_keys`
- problem: `logging.redact_keys` reads like a working safety setting, but changing it does nothing.
- proof: proven by grep: `guardian_mode`, `system_log`, `events_log`, `decisions_log`, `errors_log` and `redact_keys` have no hit in `sai`, `ui/src`, `tests` or `scripts`, and `sai` has no direct lookup of the `paths` or `logging` sections
- change: delete those keys. `guardian_restricted` and `answer_then_relate` stay; `sai/core/identity` and the runtime read them.
- blast radius: none found
- size: S

## Smaller notes (not counted)
- CI runs `test_code_rules.py` and `test_import_direction.py` in their own step and again inside the full suite. The separate step has its own environment (`CODE_RULES_BASE`), so the fix is `--ignore` for both in the full run.
- No workflow runs the desktop's Rust tests (`cargo` and `desktop/` do not appear under `.github/`); they run only when someone follows `desktop/README.md`.
- `scenes: {}` in `build_docs_bundle.py` is always empty.
- Checked and dropped: `eval_essence.py --live` does not write into real data (`ModelRouter()` keeps its call log in memory); every file in the `_QUICK_RELPATHS` list exists; no test imports a `sai` module that is gone.
