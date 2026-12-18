# no-comments run: batch notes

Working notes kept during the run, one line per batch: what each comment-sicko batch flagged. Line numbers are after the edits.

## Wave 1 (batches 0-7): 75 files, +665 / -1958, code identical (codesame), prose_check 0
Deleted ~520 comments, shortened ~190. All `# noqa: BLE001` / PLW1509 / pragma no cover in scope removed (repo has no ruff/flake8/coverage config).

Priority MUST KILL (correctness/safety):
- sai/attachments/extract.py:274 run_pdf_worker preexec_fn in a ThreadingHTTPServer process (subprocess docs: unsafe with threads, possible deadlock); was hidden by noqa PLW1509
- sai/connectors/web/fetch.py:169 SafeFetcher(backend=...) injection skips _GuardedBackend address check
- sai/jsonl_store.py:94 read_jsonl_safe returns zero rows on read_bytes failure (the F05 "no data" illusion)
- sai/docs_source.py:531 retire_spec_section appends assuming `retired` is the last key
- sai/connectors/youtube/transcript.py:379 _language_hint returns zh for Japanese with kanji
- sai/connectors/youtube/transcript.py:640 YtDlpTranscriptProvider has no real download path
- sai/cognition/grounding.py:20 MATERIAL_BUDGET_CHARS copies read_now PROMPT_CHARS
- many `except Exception` to narrow (candidates/collection _load_existing, claims._load, growth.py, growth_engine 3x, cache._read_json, notion client 2x, web extract _parse, youtube client 2x, gemini 2x, transcript available, memory_manager.status, jsonl_store:109)
Shape MUST KILL: ~60 renames / extract-named-predicate / Literal-or-Enum for string fields (see batch reports).

HOLD (external rule unverified, comment kept):
- archive_export.py:48 _MAX_DIR 247 (CreateDirectory minus 12); :42 COM0/LPT0 reserved
- growth_engine.py:315 Qwen enable_thinking False harmless
- extension background.js:30 openPopup needs gesture; youtube.js:144 stale player response; captions.js:35 kind asr
- transcript.py:392 auto-captions roll; :288 SRT index line
- notebooklm no public API; notion internal URL shape; synced block ancestors; gdrive 10MB export etc (6 more, from memory)
- store.py:50 Path.resolve race with os.replace on Windows
- youtube client.py:41 video id 11 chars; gemini.py:3 timestamp drift; gemini.py:204 output_text field
Agents note: some keeps cite Python/Pillow behaviour from memory.

## Wave 2
- b11 models/providers (12 files, 82 comments): priority MUST KILL route_health.py:130 _save swallows write failures; provider_chain next_round_wait_s ignores `code`, TIMEOUT wait mismatch with route_health; hermes provider is a stub; openai DEFAULT_HIGH_MODEL dead; many broad excepts. HOLD codex_cli plan terms, codex debug models, no system slot; openai gpt-5.6-luna temperature.
- b14 runtime cognition_worker/context/conversation (91 comments): priority MUST KILL conversation.py:46 DELETED threads still read by all_messages (old comment claimed unreachable); context.py:349 _format_knowledge dead; context.py:371 swallow; context.py:244 HYBRID_CATALOG_LIFT mixes score scales; conversation.py:363 same-second ordering relies on stable sort.
- b15 core.py (126 comments): MUST KILL core.py:1746 PersistenceError swallowed on update_thread; :1599 session rebind invariant; :544 same-second ordering; :1854 reads private _persist; :2042 None trick to bypass early return. Agent flags deleted no-ID safety notes near old lines 1594, 1606, 2343: check, offer encode.
- b12 models routing/schema/secrets/usage (110): priority MUST KILL secrets.py:162 key_line misses python-dotenv quoted key 'NAME'=v, so a revoked key line survives and the key comes back; schema FALLBACKABLE_ERRORS dead alias; TRANSIENT_ERRORS unused by routing; routing _fallback_chain duplicates _seed_with_subscription.
- b9 knowledge library* (210 lines deleted): MUST KILL library.py:815 _staging_visible duplicated in core.py:1664; library.py:800 owner None cached only for one case; library_jobs.py:628 _save re-merges cancel_requested_at; :853/:937 broad excepts; :790 stop policy table; library_reorg REORG_PROMPT_HEAD exists for tests.
- b8 knowledge contradictions/domain_report/ingestion (99 comment lines, 16 docstrings): MUST KILL ingestion/extract.py:11 ExtractionProvider unused Protocol; pipeline.py:259 broad except hides programming errors; domain_report.py:651 re-raise loses traceback; collection.py:235 shared cached dict mutable; collection run_id positional. Also fixed a quality.py example garbled by the earlier unslop pass.
- b10 knowledge store/validator, models base/embedding/errors/catalog/sweep (59 deleted, 19 shortened): finding models/errors.py: old DashScope 429 Throttling.AllocationQuota (free quota out) matches `throttl` first and is classified RATE_LIMITED (possible real bug, no code touched). MUST KILL validator.py dead pass branches 75/118/156/172; workspace_store broad excepts 287/302 and duplicated atomic write; research_claims "candidate" compat field.
- b13 paths/perception/retrieval_server/runtime a-c (109 deleted): MUST KILL citations.py:40 code_spans duplicated parser with ui citationText.ts; citations nonce fence repeated in context.py and read_now.py; :566 order-dependent rewrite; about_you.py:262 prompt-injection order; retrieval_server as_probability guesses logits; cognition_job stale check via timestamp strings. HOLD capture.py hello_proof Chrome omits Origin on background GET.
- Inconsistency: b7 doctor, b12 routing, b15 core kept `# noqa: BLE001`; others deleted. Decide one rule at the end.

## Wave 3
- b22 self_review.py (16 del, 5 short): MUST KILL _create_or_update_proposal observation/text_fields computed separately, must stay in sync.
- b16 runtime daily/domain_* (54 del, 30 short): fixed 4 false comments (normalize_label, rename aliases, domain_signal "WORLD-001B not yet", NEEDS_SHELF_REASON). MUST KILL domain_formation NEEDS_SHELF_REASON unused export; daily RLock reentrancy unclear; ~14 blind excepts.
- b17 epistemics/essence/events/excerpts/growth_service/heartbeat/history (~70 del): MUST KILL essence.py:735 PIPELINE_VERSION manual bump (stale results if forgotten); essence parse smuggles _raw; excerpts _LINK_RE ReDoS rationale; 10 blind excepts. HOLD essence ESSENCE_MAX_TOKENS groq reasoning tokens.
- b19 memory/outcome/personal_context/proposal/query_rewrite/read_now (~60 del): MUST KILL read_now.py:586 matches "503"/"429" in exception text; personal_context supersede order (create then archive) duplicated in correct/update_supersede; read_now _PASTE_INTRO fixed intro list treats unmarked pastes as the person's own words; read_now _write_text eviction excludes new file by p != path.
- b20 refine/refine_structure/reflex/research (120 comments, 23 docstrings): risk noted: _figures_by_runs, _results, _keep_clear_sources docstrings were the only written spec. MUST KILL research.py:926 catches BaseException; :628 matches reason-string prefix; :931 abandoned daemon threads; reflex _dir_ready after workspace reset; research _TWO_LABEL_SUFFIXES hand public-suffix list.
- b18 http_input/hybrid_retriever/integrity/knowledge_retriever/learning/letter/lexical_bridge/librarian (net -193): MUST KILL letter.py:248 privacy rule (answers only in content, title goes to model) by convention; letter today_letter only confirmed PC changes reach prompt; hybrid_retriever PASSAGE_CHARS judges long passages by first 1200 chars; permit(0)/permit(n) dual meaning; librarian/library_reorg PROMPT_HEAD markers for tests. HOLD RELEVANCE_MIN Qwen3-Reranker calibration.
- b23 server.py (114 del, 65 short, net -298): MUST KILL :352 _LINGER_MAX_BYTES hardcoded instead of from json_body_bytes; :712 JOB_STREAM_PING_S must be < handler timeout; :720 watch_jobs subscribe-before-replay order; :1790 _capture_cors smuggles flag via instance attr; :2752 external pokes at router._availability_cache. Check: _store_state docstring (OFF/DEGRADED values) deleted, maybe UI contract. HOLD :1776 Chrome background GET omits Origin.
- b21 research_service/retrieval_service/review/schema/search/self_document/self_portrait (~114): replace_all on noqa merged 6 lines in research_service, agent fixed; added linesame.py check (0 offenders across 187 files). MUST KILL research_service holds whole SaiCore, core calls its private _research_* steps; _stored_receipt getter writes and swallows OSError; search SearchBudget thread lock only (two runtimes double-reserve); Brave adapter ignores time_range; portrait _commit ':more' digest sentinel. HOLD retrieval_service Windows rules x3.
Wave 3 verified: 187 files, codesame 0, linesame 0.

## Wave 4
- b31 tests/knowledge 2 (182 comments): MUST KILL test magic numbers (sleep 1.1 for second-precision timestamps, SimQwen 9.0s, QWEN_TIMEOUT 900 x3). Data-table comments like "# 盒 became 箱" removed; easy to restore from diff if wanted.
- b28 scripts 2 incl prose_check.py (79 del): MUST KILL purge_records read_rows blind except; ui_fixtures monkeypatches clock/ids/private methods; prose_check regexes to split into named parts. Kept platform notes (cp950 stdout, Windows rmtree, Excel BOM from memory).
- b30 tests/knowledge 1 (280 del, 5 kept): MUST KILL tests rely on side effects (list_sources warm cache), monkeypatch loaders/private resolvers, magic thresholds (0.2 measured 0.147).
- b27 scripts eval/library_benchmark (154 ops): fixed false comments (QWEN_TIMEOUT, eval_support --help "no network", essence per region). MUST KILL scripts forge UI Origin header (import_sai_domain, library_benchmark); eval_cross_region pokes store._lock/_by_id; REJECTION_REASONS parses production error text; library_benchmark exhausted() wrong when quota+cooldown mix. Pre-existing joined line library_benchmark.py:778.
- b24 session/skills/stream/support/turns/ui_static/understand (123): MUST KILL understand.py:378 _numbers_agree dead; understand _HEDGE duplicates support _HEDGE and disagrees; _content duplicated; turns.turn_lock stripes (different keys block each other); stream _job_runs unbounded; understand _RUNNING single-process guard; stream emit swallows listener errors. Risk: support _NOT_NEGATION rule comments shortened, rules now only in regex. HOLD Qwen enable_thinking.
- b29 scripts validate_docs (protected path, comments only)/verify_log_corrections/world_history_benchmark + tests conftest/isolation + tests/knowledge a-e (184 lines, 15 docstrings): MUST KILL validate_docs 8 blind excepts; world_history GET /v1/world/history writes a snapshot; conftest env order dependency; test_archive_export _CRASH_CASES comment claimed 3 fields; dead branch return {}.
- b26 sai small modules + scripts a-e (122 del, 16 short): fixed wrong docstrings (diag_runtime_net "::1" claim; claims_check first line; ctx usage adds budget). MUST KILL diag_runtime_net ::1 dead branches + BaseException catches; build_docs_bundle markdown_headings duplicates UI headingIds.ts; cleanup_test_data copies reset service wiring and calls store private method; _backfill_history.py deprecated script to delete.
- b25 understand_numbers/versions/weekly/world_* (91 del, 16 short): fixed false docs (WorldResetError never raises after replace; world_router "silently dropped"). MUST KILL world_router build_routing_prompt truncation can cut the conversation (old comment said never); world_router.normalize duplicates grounding.normalize; world_reset ownership inferred from first raw row lifecycle key; versions/weekly process-only locks. HOLD os.replace atomic on Windows.

## Wave 5
- b36 tests knowledge_trust/lib_* (181 del): MUST KILL openai-compatible available() touches network once configured; fake relies on call order; test copies qwen timeout 60.0.
- b34 tests cleanup..domain_reflex (189 del): removed a false comment (MVP-004 accepts Outcome for lost run). MUST KILL tests rebuild store write shapes by hand; read private _login_proc.
- b39 tests living_004* (161 del): MUST KILL BaseException catch in thread helper; timing precondition in _late.
- b37 tests living_002* (79 del, 13 short): fixed 2 docstrings broken by the earlier em dash pass; removed a false mojibake comment (cp1252 not cp950/latin-1). MUST KILL test_living_002c.py:344 `assert ... or True` always true; :959 asserts on a token never in input; test_e2 matches source text.
- b35 tests eval..k003b (175 del): MUST KILL test_foundation_corr002.py:198 `!= "unknown" or True` always true; stats["persistent"] means requested not written; env_local helpers mutate os.environ. HOLD Chrome Selection.toString x3 in test_excerpts_m2.
- b33 tests audit_corr_001b..chat_retrieval_budget (243 lines): also removed `# type: ignore` (no type checker configured). MUST KILL sleep-based race in 001c:269; Path methods overwritten instead of monkeypatch; BaseException in threads.
- b38 tests living_003*/004 epic/004b (107 del, 26 short): fixed/removed 3 false docstrings. MUST KILL two more always-true `or True` asserts (test_living_003.py:317, test_living_004b.py:352); test_living_003.py:542 docstring claim not proven; live_003b lock test sleeps instead of Barrier.
- b32 tests runtime/sandbox/audit_00x/audit_corr_001 (~75 del): MUST KILL test_audit_corr_001.py:302 except Exception returns so the test passes on any error; test_about_you_330 ALL_BLOCKS duplicated with MarkdownEditor.test.tsx; _build_core annotated -> SaiCore but returns tuple. Kept 12 `# type: ignore` (inconsistent with b33/b35 which removed them).
Wave 5 done.

## Wave 6
- b42 tests providers..retrieval_hybrid (120 del): MUST KILL test_realuse_corr_001.py:396 asserts on MarkdownMessage.tsx source text after stripping a comment phrase (watch when ui comments change); router private _availability_cache cleared in tests.
- b40 tests living_004r*/log_correction/model_*/mvp001-002 (197 del): MUST KILL test_mvp002.py:96 always-true conditional assert; :298 dead `if False` branch; :151 name says constraint always selected but asserts it is not; invisible ZWJ/ZWNJ chars in parametrize data.
- b44 tests runtime_chat_003d..settings_002_5 (159 del): MUST KILL test_runtime_settings_002_1.py:67 always-true or-assert; OpenAICompatibleProvider takes no transport so tests replace httpx.Client globally; load_dotenv_once hidden side effect. HOLD AdGuard chunked rewrite, DashScope per-model quota, qwen-mt system 400, SO_LINGER RST.
- b45 tests runtime_settings_003..sec_http_oversize (97 del): MUST KILL fixtures imported across test modules (move to conftest); range(1001) hardcodes max_recent+1. HOLD AdGuard loopback behaviours, Windows timer resolution.
- b41 tests mvp003..providers_exit (116 lines + 67 trailing): CHECK test_mvp003.py:286 run_ingestion without staging_root writes into data/knowledge/staging/ then rmtree (agent claim; verify against conftest sandbox); mvp004 0.55 copied from learning.py; provider_keys isolated_env lists env vars because dotenv leaks .env.local into os.environ. HOLD Anthropic low-credit error shape possibly outdated.
- b43 tests router_pinning..runtime_chat_003c (198 lines): MUST KILL magic 259 for STILL_ACTIVE; parametrize ids in comments; shown.index as implicit assert. HOLD Chrome nowrap mark edge, Chrome zh-TW PDF radical code points.
- b46 tests sec_*/self_*/skills/status/terminology/test_isolation (189): MUST KILL test_sec_source_path_001 _serve points Knowledge at the real workspace (needs isolated copy); :169 weak assert; test_terminology STRING_LITERAL misses multi-line template literals; status_fast probe race. HOLD AdGuard x5.
- b47 tests test_isolation_002_vite..world_001b (85 del + 84 banner rules): MUST KILL ui_fixtures.generate mutates os.environ SAI_ROOT; conversation create_thread cannot take a clock; weekly tests rely on UTC+8 local time.
Wave 6 done.

## Wave 7
- b50 ui components (68): removed `eslint-disable react-hooks/exhaustive-deps` in Listbox useClickOutside (stale closure: Select close is new each render). Check oxlint/CI. MUST KILL Toast useEffect [] reads prop duration via sync (stale); Toast Esc layering by DOM sniffing (ENGINE_LAYERS, ESC_FOCUS, hintFocused); Input aria-invalid vs d-input on label; Listbox popover overflows right edge.
- b48 tests world_001c-e2/ui tests (87 del): MUST KILL DomainCandidateStore.confirm confirms by id without workspace check (cross-workspace isolation only at graph read; test name claims mutation blocked); test_job_store_refuses_when_not_persistent checks a flag, nothing refuses; file_path()/SaiCore default stores point at real data/ regardless of persist flag (out of scope note).
- b55 ui sai-home chat/collection/highlight (93 del): removed exhaustive-deps disable in ActivateConsent (effect uses runIds, deps on joined key). Needs a lint check. MUST KILL HighlightStore loads at most 500 highlights and swallows errors; Inspector re-appends portal each render because replica engine clears root; Sticky width copies CSS calc.
- b49 ui e2e/scripts/App/components a-c (169 comments cut to 19): MUST KILL app swallows clicks while star map zooms (tests retry with toPass); smoke tests mutate shared runtime and depend on order; check-citations instruments source by string replace. HOLD fontTools lazy-table reload.
- b52 ui docs/home part (41 del, 18 rewritten): MUST KILL AssistantMessage casts to string to compare 'ENQUEUE_FAILED' missing from CognitionJobStatus union; CitationMark checks page via Chinese title text; roadmapMap ACROSS=1 makes math dead; docs.css !important over xyflow defaults. Removed false asList comment (LogEntry is a union now).
- b51 ui components css/design/dev-docs (141 del, 20 short): MUST KILL tokens.css --sai-focus-ring wrong color in light theme (trap token); z-index literals 10010/10020; components.css drawer double-class specificity hack; editor.ts empty catch now (lint check).
- b54 ui home hooks/runtime/chat (208 del, 29 short): found real CSS bug runtimeCircuit.css `margin-top: -var(--sai-space-52)` invalid (needs calc). MUST KILL phases.ts EVENT_TO_STATE copies sai/runtime/events.py; useConversation reasoning flag synced by hand; markSent claims every uploaded file; runtimeTrace detail stores numbers as strings; Feedback one request per answer.
- b53 ui home main (122 del): removed false claim (private window localStorage). MUST KILL citationText duplicates runtime leak cleanup and the code_spans parser; home.css enforces one-popover-at-a-time with :has CSS; SaiCore halo size tied to camera frustum. Out of scope: SaiCore.tsx not imported anywhere; .sai-stage/.sai-presence CSS maybe dead; WhyPanel Esc lacks stopPropagation.
Wave 7 done.

## Wave 8
- b62 vite.config.ts (14 del): MUST KILL runtime port derived twice (apiLocal, apiProxy); runtimeStarting boolean guard; stopSai name.
- b57 ui self/settings/shell (72 del, 9 short): MUST KILL dead CSS .sn-spin/.sn-orbit; DataSkips dismissed state only in localStorage; Drive OAuth TTL 600_000 magic; removing a key leaves system env key (extra status call); !important over Sai Core size.
- b58 ui search/settings/v84 workspace (130 del): MUST KILL SaiWorkspace.tsx:591 effect omits onThread/onGo deps (correctness); ConceptPanel waiting can hang forever; DataVolumeSwitch reloads the page; star map hold/restart state spread; model-picker.css legacy styles. Kept `shortcut:` notes (some agents deleted them, inconsistent).
- b59 ui v84 library/orbState (142 del): REAL BUG library/model.ts:227 `needs` dedupes conflicts by region name while essences key by region id (two regions with the same name hide one conflict). Removed exhaustive-deps disable in LibraryScreens ReorgScreen (lint check). MUST KILL module-level removedRefined Map; magic phase -2; SEEN_JOBS/SEEN_PENDING derived from runtime caps by hand.
- b56 ui highlight/knowledge/onboarding/self (89 del): MUST KILL knowledge/model.ts claim/claimsOf/looseClaims always empty but exported and counted; concept in two domains drawn only once; useChatHighlights 120ms timer races openThread scroll; FirstRun hand-rolled modal via inert. HOLD Selection.toString block breaks.
- b61 ui i18n/lib/runtimeApi (41 del, 13 short, 2 JSDoc moved to the right function): MUST KILL runtimeConnection deriveConnectionState copy of noteRuntimeUnreachable has diverged; runtimeKnowledgeSearch `limit` only slices client side. Removed a false index.css claim about daisyUI dropdown.
- b60 ui replica engine/css/tests (135 del): removed // @ts-nocheck (checkJs off, inert). MUST KILL engine.js untyped 120KB; __metric returns 0 for unknown; dead branch drawTerrainV8 !d.real; workspace.css hides #mapside on phones (feature gap). HOLD getBBox on hidden map throws (old Firefox).

## Blind excepts uncovered by the final suppression sweep

- sai/doctor.py:54: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:64: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:81: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:91: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:110: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:129: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:150: except Exception as exc:  # noqa: BLE001
- sai/doctor.py:163: except Exception as exc:  # noqa: BLE001
- sai/models/routing.py:485: except Exception:  # noqa: BLE001
- sai/models/routing.py:847: except Exception:  # noqa: BLE001
- sai/models/routing.py:870: except Exception as exc:  # noqa: BLE001
- sai/models/routing.py:930: except Exception:  # noqa: BLE001
- sai/models/routing.py:959: except Exception:  # noqa: BLE001
- sai/models/routing.py:1005: except Exception as exc:  # noqa: BLE001
- sai/models/routing.py:1261: except Exception as exc:  # noqa: BLE001
- sai/models/routing.py:1311: except Exception as exc:  # noqa: BLE001
- sai/models/secrets.py:69: except Exception:  # noqa: BLE001
- sai/runtime/core.py:106: except Exception:  # noqa: BLE001. Version visibility must never break startup
- sai/runtime/core.py:119: except Exception:  # noqa: BLE001
- sai/runtime/core.py:471: except Exception:  # noqa: BLE001. A damaged jobs file must not stop the runtime
- sai/runtime/core.py:789: except Exception as exc:  # noqa: BLE001
- sai/runtime/core.py:1298: except Exception:  # noqa: BLE001
- sai/runtime/core.py:1965: except Exception:  # noqa: BLE001
