# Slice ui-rest
Status: ISSUES
Files read: every non-test .ts/.tsx file in the slice, plus `home/home.css`, `home/homeUx.css`, `sai-home/shell/sai-home-next.css`. Not read in full:
- The other CSS files (`docs/docs.css`, `docs/reading.css`, `docs/architecture-atlas.css`, `design/*.css`, `settings/*.css`, `components/**/*.css` and smaller ones): checked by script only (unused classes, repeated selectors, unused tokens).
- The test files: only `home/useConversation.reveal.test.tsx` and `dev-docs/docsIndex.test.ts` were opened (in part); the rest were only searched.
- The locale JSON files: checked by script (key parity and unused keys).
- `docs/handbook/reference/developer/design-rules.md`, which `DESIGN.md` points to.

Paths below are relative to `ui/src/` unless they start with another top-level folder. The proof tests are outside the repo in `C:\Users\Wade_TPE\AppData\Local\Temp\claude\s\005264309675\scratchpad\ui_rest\proof\` (`conv.test.tsx`, `note.test.tsx`, `docs.test.tsx`, `vitest.config.mjs`). Run from `ui/`: `node node_modules/vitest/vitest.mjs run --config <that folder>/vitest.config.mjs`. Each test states the correct behavior and fails today; `docs.test.tsx` always fails because it only prints page sizes, so rewrite its assertion before reusing it.

## Health
The shared controls, settings, onboarding and self pages are sound. The feature folders are not old and new generations: `home/` is the live conversation engine and message rendering used by `sai-home/chat` and `v84`, and `docs/` holds the views that the dev-only `dev-docs` portal mounts. No whole feature folder is unmounted, but the retired orbit home and runtime circuit left a lot behind in CSS, locale keys and a 450-line trace layer. The biggest problem is `home/useConversation.ts` (563 lines). Its ownership guard (`ConversationLifecycle`) covers the streamed answer but not opening a thread, reconciling, a failed send or the staged context, so state from one conversation lands in another.

## Findings (ranked, at most 15)

### F1 State from one conversation lands in another
- severity: high
- kind: bug
- evidence: `home/useConversation.ts:114, 133, 222, 377-401, 406-435, 440-464, 466-470`; `home/conversationOwnership.ts`
- problem: Five paths skip the ownership check. (a) Open thread A, then B; if A answers last, the screen and `sai.lastThreadId` show A. (b) Send in A, open B while A is pending: the composer is enabled but `inFlight` is still true, so a send in B returns false with no message. (c) The send in A then fails: A's text is put in B's composer. (d) The send in A fails with a network error after the user opened B: `reconcile` switches the screen back to A. (e) `askAbout` stages a context, the user opens another thread and sends: the unrelated message carries the old `selected_context` to the model.
- proof: proven (`conv.test.tsx` tests 1 to 5 all fail: threadId 'A' instead of 'B'; submit returned false; input 'text of thread A'; threadId 'A' instead of 'B'; sent options contain `"selected_context":{"kind":"concept","id":"c1"...}`)
- change: Add one `showThread(detail)` (setThreadId, title, remembered id, messages) and one `leave()` (switchTo, abort or detach the pending request, clear `inFlight`, reasoning, stage, draft, carried context, delivery). Make `openThread`, `startNewThread` and `removeThread` call `leave()`. After every `await` in `openThread`, `reconcile` and the catch/finally of `submit`, check `lifecycle.owns(token)` before setting state. Decide in the change whether leaving keeps the old turn running on the runtime; today it does.
- blast radius: `home/useConversation.ts`, callers `sai-home/chat/ChatView.tsx`, `ThreadList.tsx`, `v84/SaiWorkspace.tsx`; `useConversation.reveal.test.tsx`, `ChatView.test.tsx`, `ThreadList.test.tsx`. Move the five proof tests into the repo.
- size: M

### F2 The retired runtime circuit still runs behind every chat
- severity: high
- kind: dead
- evidence: `runtime/runtimeTrace.ts:1-299`, `runtime/useRuntimeCircuit.ts:1-150`, `home/useConversation.ts:22, 129-130, 144-152, 190-203, 253, 327, 390, 483, 518, 549`; `docs/source/CURRENT_STATE.json:260` ("retired_on 2026-11-01, replaced_by nothing")
- problem: `useConversation` returns `circuit`, and no component or test reads it. The trace projection, replay, expanded, refresh and unavailable state are computed for nobody. Opening a thread still sends two extra requests (`runtimeRunEvents`, `runtimeCognitionJobForRun`), and a running turn polls every 450 ms without waiting for the previous poll. Only the phase string that `tick` returns is used.
- proof: proven for the missing consumer (`git grep` for `.circuit` and the hook's names over `ui`, `tests`, `scripts` finds only the two files and `useConversation.ts`)
- change: Delete `features/runtime/`, the circuit calls and `restoreLatestTurn`. Take the phase from the stream's own `stage` and `chunk` events (see F3). Then delete what loses its last caller, after a grep: `runtimeCognitionJobForRun`, `primeCognitionJob`, the `job` half of `useCognitionJobStatus.ts`, `stateForEvents`.
- blast radius: `useConversation.ts`, `useCognitionJobStatus.ts`, `phases.ts` and `phases.test.ts`, mocks in `useConversation.reveal.test.tsx`; `lib/runtimeApi/chat.ts` (the other reviewer's slice)
- size: M

### F3 Event polling moves the phase backwards while an answer streams
- severity: medium
- kind: bug
- evidence: `home/useConversation.ts:192-203, 291`; `v84/orbState.ts:22-25`; `home/phases.ts:26-51`
- problem: The first chunk sets the phase to "responding". The 450 ms poll keeps running and the run's last event is still `model.request.started`, so it sets the phase back to "model". `orbState` then returns `think` instead of `answer` while text is on screen.
- proof: proven for the phase (`conv.test.tsx` test 7: "phase at chunk 4 after 2 run-event polls 3"); the orb effect is inferred from `orbState`
- change: Remove the poll with F2. The phase becomes: sending, `stage` from the stream, responding at the first chunk, failed on error. If the "understanding", "routing" and "relating" labels must stay, ignore a polled phase lower than the current one.
- blast radius: `useConversation.ts`, `ChatView.tsx` `PhaseLine`, `v84/orbState.ts`, `phases.test.ts`, `saiChat` `phase.*` keys
- size: S

### F4 Stopping the first turn of a new conversation leaves it out of the thread list
- severity: medium
- kind: bug
- evidence: `home/useConversation.ts:347-376`
- problem: The stop path sets the new thread id but never calls `loadThreads()`, so the conversation is missing from the sidebar until something else reloads the list. The path also gives up after 20 tries of 50 ms; if the row commits later, the message stays in the pending style with no error and no retry.
- proof: proven for the list (`conv.test.tsx` test 6: threadId is 'N', `runtimeListThreads` was not called again); inferred for the give-up case
- change: Call `loadThreads()` after the stop settles. When the turn is not found in time, use the same `reconcile` and `unknown` delivery path as a failed send, instead of ending silently.
- blast radius: `useConversation.ts` only; add a stop test
- size: S

### F5 The "about you" note can start two saves with the same base version
- severity: medium
- kind: bug
- evidence: `sai-home/self/AboutYouNote.tsx:119-137, 139-148, 233`
- problem: The only guard against a second save is `status === 'saving'`, and typing during a save sets the status to `dirty`. Type, leave the field, type again, leave again before the first save ends: a second save goes out with the old `base_version_id`. When the first commits first, the runtime should answer 409 and the person sees a version conflict with their own text.
- proof: proven that two saves are sent while the first is open (`note.test.tsx`: expected 1 save, got 2); the 409 is inferred from the base-version check
- change: Keep an `inFlight` ref separate from the display status. `save()` returns while it is set; the existing "value changed, schedule again" branch then sends the rest with the new base.
- blast radius: `AboutYouNote.tsx` and its test
- size: S

### F6 The Ctrl+K hit for "architecture" opens a blank page (dev only)
- severity: medium
- kind: bug
- evidence: `dev-docs/docsIndex.ts:12`; `dev-docs/DevDocsView.tsx:45-58`; `dev-docs/docsIndex.test.ts:29-33`
- problem: The search index lists `/docs/architecture`, but the portal has no such route; the map is at `/docs/roadmap`. The existing test fixes the wrong key in place.
- proof: proven (`docs.test.tsx` renders each hit: `docs:architecture` gives 0 characters, every other view 838 or more)
- change: Replace the entry with `['roadmap', 'docs/source/ROADMAP.yaml']` and its `nav.architecture` label. Share one view list between `docsIndex.ts` and the routes so they cannot differ. `dev-docs/**` is the architect's area in `AGENTS.md`, so the change needs that role.
- blast radius: `docsIndex.ts`, `docsIndex.test.ts`
- size: S

### F7 About 600 lines of CSS style screens that no longer exist
- severity: medium
- kind: dead
- evidence: `sai-home/shell/sai-home-next.css` (about 199 of 269 lines: `sn-composer, sn-summon, sn-vp, sn-world, sn-node, sn-core, sn-insp, sn-panel, sn-activity, sn-answer, sn-collection`), `docs/docs.css` (about 342 of 989: `docs-shell__*, docs-arch*, docs-archnode*, docs-chip(s), docs-status, docs-header, handbook__nav/eyebrow/note/section/banner`), `docs/reading.css` (about 33 of 105), `sai-home/growth/growth.css` (about 21 of 47), `sai-home/self/selfDocument.css` (`sn-self-nar*, sn-self-cite`), `sai-home/settings/sai-setup.css` (`sn-set-startup, sai-select, sn-set-core`)
- problem: The orbit home and the old docs shell are gone, but their styles ship. `sai-home-next.css` loads with the main workspace (`v84/SaiWorkspace.tsx:41`), although its live rules (`sn-root, sn-top, sn-brand, sn-crumbs, sn-dock`) are used only by the dev-only `StandaloneDevDocs.tsx` and `Dock.tsx`. `docs.css` is near the 1000-line cap because of dead rules, not because it was squeezed.
- proof: proven for a sample (`git grep` over `ui sai scripts tests desktop .github .claude docs` for 11 of the class names finds only the CSS files, an old prototype, a dated report and the allowlist entry for `sn-set-startup`); the other names and the line counts come from a script over class names, so check each selector before deleting
- change: Delete the dead rules. Move the live shell rules to a file that `StandaloneDevDocs.tsx` imports and drop the import from `SaiWorkspace.tsx`, after checking that nothing there depends on them. Keep dynamic classes such as `is-planned`.
- blast radius: `design/native-controls.allowlist.json:147, 157, 162`, `design/tokens.lint.test.ts` counts, e2e screenshots
- size: L

### F8 About 180 locale keys per language have no user
- severity: medium
- kind: dead
- evidence: `locales/{zh-TW,en}/common.json` (66: `hud.*, runtime.*, settings.webSearch.*, settings.youtubeTranscript.*, settings.engines*`, `actions.play/pause/enter`, `scope.workspace/knowledge_pack/staging`), `home.json` (28: `idle.*, presence.*, history.*, state.*, mode.*`), `saiSelf.json` (about 45: `narrative.*, guesses.*, topic.*`, some `item.*`), `saiShell.json` (39, mostly `library.src.*` and `library.evidence.hint*`), `saiSetup.json` (5: `startup.*, keys.title`), `docs.json` (3)
- problem: The keys belong to removed screens and are still translated and shipped. Both languages have the same keys in all nine files, so there is no one-language-only key.
- proof: inferred (script: no literal use of the key and no template string with its prefix in production code; no literal use in tests or e2e). The `saiWorkspace` keys the script lists are NOT dead; `v84/replica/markup.ts` uses them.
- change: Delete the keys in both languages. Add a check beside `tests/ui/test_ui_i18n.py` that fails on a key with neither a literal nor a template-prefix use, with an allowlist for `markup.ts` and `engine.js`.
- blast radius: locale files, `tests/ui/test_ui_i18n.py`
- size: M

### F9 Settings has its own translation table outside i18n
- severity: medium
- kind: structure
- evidence: `settings/settingsCopy.ts:4-138, 154-157`; `settings/statusLanguage.ts:17, 115-133`; `settings/ProviderControl.tsx:36-44, 320, 496`
- problem: The provider settings use Chinese sentences as keys into a 133-entry English map, so the locale parity test does not cover them and a missing entry shows Chinese to an English user. `UNVERIFIED` ('未驗證') is missing today. About 25 entries belong to removed process controls, one has a Simplified character ('请贴上 API Key'), and `routeSentence` detects the language by checking whether a translation differs from its key.
- proof: proven for the missing entry (script compares the Chinese string literals in `features/settings` with the map); whether the runtime sends `UNVERIFIED` for a current provider was not checked
- change: Move the used strings to a `saiSetup` `engines.*` block in both locale files, return keys from `statusLanguage.ts` and `modelStatus.ts`, use whole sentences with parameters for `routeSentence` and `checkReport`, then delete `settingsCopy.ts` except `notSavedReason`.
- blast radius: `ProviderControl, ChainOrder, ModelPicker, SubscriptionLogin, statusLanguage, modelStatus`, `sai-home/settings/OutboundSwitches.tsx`, the tests of those files
- size: M

### F10 Provider key entry is written four times
- severity: medium
- kind: duplicate
- evidence: `sai-home/settings/SettingsView.tsx:73-115`; `sai-home/settings/OutboundSwitches.tsx:147-195`; `sai-home/onboarding/FirstRun.tsx:108-121, 223-233`; `settings/ProviderControl.tsx:30-34, 401-505`; id lists at `sai-home/settings/modelKeys.ts:3` and `settings/ProviderControl.tsx:30, 401`
- problem: Four forms save a provider key with their own busy state and result handling, and the provider ids are listed three times. The lists differ: the add drawer omits nvidia and cerebras. The add drawer also ignores the `written` list in the reply, so it can close as if the key was saved when it was not; the other three check it.
- proof: inferred (read the four paths)
- change: One `useSaveKey(id)` hook on top of `saveModelKey` and one `KeyForm` component. Derive `KeyId` and the add presets from `KEY_IDS`. Put both settings folders in one place; `sai-home/settings` and `features/settings` form one screen and import each other's parts.
- blast radius: the four files above and their tests
- size: M

### F11 The Markdown answer is parsed again from the start on every streamed chunk
- severity: medium
- kind: perf
- evidence: `home/useConversation.ts:285-311`; `home/MarkdownMessage.tsx`; `home/citationText.ts`
- problem: Each chunk maps the whole message array and re-renders the live answer, which scans the text for code spans twice and runs react-markdown over all of it. The cost grows with the square of the answer length.
- proof: inferred (not measured; measure a long answer before changing it)
- change: Collect chunks in a ref and flush once per animation frame, flushing before `answer`, stop and failure. Compute the code spans once per render and pass them to both citation functions.
- blast radius: `useConversation.ts`, `citationText.ts`, `citationText.appearance.test.ts`, `useConversation.reveal.test.tsx`
- size: S

### F12 Knowledge and import code sits in the old home folder and computes values nobody reads
- severity: medium
- kind: structure
- evidence: `sai-home/knowledge/model.ts:21-22, 27-36, 122-164`; `sai-home/knowledge/library/model.ts:87`; `sai-home/shell/useHomeLive.ts`; `sai-home/shell/orbitTheme.ts:11-24`; `knowledge-universe/candidateReview.ts:70`
- problem: `sai-home/knowledge` is used by `v84` and has no screen of its own. `buildKnowledgeIndex` builds `counts, totals, capped, evidence, evidenceOf, relationsOf` and `domainOf` on every workspace load, and only `knowledge/model.test.ts` reads them. `useHomeLive.ts` is not a hook; it holds the `isKnowledge` filter. `orbitTheme.ts` reads a `sai.home.theme` value that no code writes.
- proof: inferred (`git grep` for `ix.`, `index.`, `idx.` and `model.` followed by those fields finds only the test; let `tsc` confirm after removal)
- change: Move `knowledge/`, `collection/` and `isKnowledge` to where `v84` keeps its library code. Reduce `KnowledgeIndex` to the fields in use. Replace `PALETTES[readTheme()].memory` in `AboutYouView.tsx` and `SelfModelView.tsx` with a CSS token and delete `orbitTheme.ts`.
- blast radius: `v84/SaiWorkspace.tsx, ConceptPanel.tsx, conceptActions.ts, replica/conceptLinks.ts`, `search/proposalRoute.ts` and their tests; agree on it with the ui-v84 slice
- size: M

### F13 Small files and exports that only their own tests use
- severity: medium
- kind: dead
- evidence: `dev-docs/devDocsEntry.ts`; `sai-home/daily/model.ts`; `i18n/collate.ts`; `assets/hero.png`; `assets/vite.svg`; `sai-home/collection/model.ts:81` `busyPhase`; `sai-home/knowledge/library/model.ts:87` `grownLabel`; `sai-home/self/model.ts:3-8, 42-54` `SelfTarget, targetForOrbitItem, NarrativePart, narrativeParts`; `home/attachments/model.ts:159` `imagesWithoutRoute`; `knowledge-universe/candidateReview.ts:70` `groupReviewCandidates`
- problem: No production code imports them; most are leftovers of the orbit home and the old review screen.
- proof: proven (`git grep` over the whole repo finds only their own tests and two scripts: `ui/scripts/check-attachments.mjs:65`, which `tests/ui/test_attachment_composer_003d.py` runs, and `ui/scripts/check-review-ux.mjs:14, 47`)
- change: Delete them, their tests, and the lines in the two scripts. `markdownRoundTrip` in `self/noteMarkdown.ts` is also test-only but checks real editor behavior, so move it into the test. `dev-docs/**` needs the architect role.
- blast radius: the tests and scripts named above
- size: S

### F14 A failed background read never recovers or never stops
- severity: medium
- kind: bug
- evidence: `home/useCognitionJobStatus.ts:44-58`; `home/ResearchPanel.tsx:237-263`; `home/ResearchEvidence.tsx:131-162`
- problem: When a job read keeps failing (for example, a job id the runtime no longer has), the hook retries every 2.5 s for as long as the message is mounted. In the two research components, `failed` is set on an error and never cleared, so "unavailable" stays on screen after a later read succeeds.
- proof: inferred (read the code)
- change: Stop on a 404 and back off on other errors, up to a limit. Clear `failed` at the start of each load. Disable the save button in the proposal dialog while a save is open.
- blast radius: the three files; `ResearchPanel.history.test.tsx`
- size: S

### F15 The composer and message styles are split over two files that override each other
- severity: medium
- kind: duplicate
- evidence: `home/home.css:28, 123-168, 198, 590-603, 843`; `home/homeUx.css:1-18`; `index.css:17-18`
- problem: `.sai-composer__inner` is defined four times and `.sai-composer__input` and the user bubble three times each. The later file replaces most of the earlier values (padding, background, border, radius), and `index.css` needs a comment telling people not to change the import order.
- proof: proven (script lists the repeated selectors; both files read in full)
- change: Merge each selector into one rule in `home.css` with the values that win today and delete `homeUx.css`. Compare computed styles before and after.
- blast radius: `index.css:17-18`, `design/tokens.lint.test.ts:21`, e2e screenshots
- size: S
