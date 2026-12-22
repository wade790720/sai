# Slice ui-v84-lib
Status: ISSUES
Files read: about 70 non-test files (`ui/src/features/v84/`, `ui/src/lib/`, `ui/` build setup, DESIGN.md and the design rules it points to).

Not read in full:
- Test files. Read only where they show how a unit is driven or pin a behaviour (`destroy`, `orb`, `ReorgScreen`, `SaiWorkspace.reload`).
- `replica/markup.ts`: one long HTML string, grepped only.
- `replica.css`, `library.css`, `workspace.css`: every rule seen, long declarations cut at the line end.
- `playwright.config.ts`, `package-lock.json`, `ui/scripts/check-attachments.mjs`, `check-citations.mjs`, `dev.mjs`, `build-fonts.py`: grepped for references only.

Proof runs: `C:\Users\Wade_TPE\AppData\Local\Temp\claude\s\005264309675\scratchpad\review\ui-v84-proof\proof.test.tsx`, output in `out.txt` beside it. It imports the real modules, runs in happy-dom with stubbed fetch, and prints what happened. Its 8 tests assert nothing, so "8 passed" means only that they ran; the printed lines are the evidence. Nothing was checked in a real browser.

Rerun from `ui/`: `npx vitest run --config <that folder>/vitest.config.mjs --reporter=verbose --silent=false`.

## Health
The React half is sound. Library screens are keyed by id, network calls go through `lib/runtimeApi/` with a lint that enforces it, and `model.ts`, `domainStock.ts`, `terrain.ts` and `conceptLinks.ts` are clean pure modules. The biggest problem is `replica/engine.js`. It is the v8.4 HTML prototype carried over as one closure of about 980 lines, `startReplica`, in untyped JS. It holds the router, history, star map, camera, terrain, weekly review and WebGL orb, all sharing mutable variables. Page changes are guarded by a `busy` flag that several callers skip, and that produces F1 and F2. The second weak point is freshness: one window event, `sai:library`, stands in for a data store, which produces F3, F4, F6 and F8.

**What engine.js is and its natural shape.** It has 1000 lines and 108,644 bytes. 117 lines are over 200 characters and the longest is 2,125, so it was squeezed to stay under the 1000-line cap. `weekActions.ts` and `weekLabel.ts` are pieces of it that already sit outside. See F5 for the split.

## Findings (ranked, at most 15)

### F1 Clicking an unknown during a map transition freezes all navigation
- severity: high
- kind: bug
- evidence: `ui/src/features/v84/replica/engine.js:305-306` (`tween`), `:407-413` (`trans` awaits it), `:414-425` (`go`, `busy`), `:516-520` (`selFrontier`, `frClose`), `:526-529` (click handlers with no `busy` check), `:990-991` (a comment that names this hazard, for resize only)
- problem: `tween()` cancels the running animation frame but never settles the older promise. `go()` is awaiting that promise, so its `finally { busy = false }` never runs and every later `go()` returns at once. Input: in a region press − (950 ms), and click a question in the side list during the move. Result: no page opens again until the browser page is reloaded.
- proof: proven. District to city, click `#mapside [data-fr]` at 200 ms, then `go('doc:letter')` and a click on 檔案庫. The stage was still `lv-city` 9.5 s later. The control run without the click reached `lv-doc`.
- change: keep the pending `resolve` in the camera code and call it when a new tween replaces the old one. Then route `selFrontier`, `frClose` and `frAct` through the same transition queue as `v84Go`. The special case in `refit` can then go.
- blast radius: `engine.js` only; add the proof as a test beside `destroy.test.ts`; rerun `mapResize.test.ts`, `starMap.test.ts`
- size: S

### F2 Sidebar clicks during a transition are lost
- severity: medium
- kind: bug
- evidence: `engine.js:416` (`if(busy||lv===LV)return`), `:755` (`openDoc` sets `DOC`, draws, then calls `go('doc')`), `:757`, `:761` (sidebar buttons call `openDoc` or `go` directly)
- problem: the sidebar bypasses `v84Go`, which waits for a transition to finish. `openDoc` has already changed `DOC` when `go` silently returns. Input: press −, then click 設定 within 950 ms. Result: the map stays and 設定 never opens.
- proof: proven. After the click and 3 s the stage was `lv-city` and the hash `#/atlas`.
- change: make `v84Go` the only entry point. `#bChats`, `#bLib`, `#bMap`, `#bReview`, `#bSelf`, `#bSettings` and `goTo` call it with a route string, and `openDoc` and `go` become internal.
- blast radius: `engine.js`; `parentChain.test.ts`, `screens.test.ts`, `pageFocus.test.ts`
- size: S

### F3 One failed refresh blanks a Library that was already on screen
- severity: high
- kind: bug
- evidence: `ui/src/features/v84/library/useLibraryData.ts:45-51`; same pattern in `ui/src/features/v84/SaiWorkspace.tsx`, the `Promise.allSettled` load effect (about lines 279-313)
- problem: a rejected read replaces good data with `null` or `[]`. The Library re-reads after nearly every action, so one dropped request turns the home and region pages into the error line and sets the proposals to none. In the workspace load, a failed `/v1/universe` on a re-read stores `ix: null`, which draws an empty star map over a full one.
- proof: proven for the Library. The tree had 3 regions; after one `sai:library` event with `/v1/library` failing, `tree` was `null` and `failed` was `true`. Inferred for the workspace.
- change: keep the previous value of each part when its read rejects, and set `failed` beside it. Show the full error screen only when there was never any data.
- blast radius: `useLibraryData.ts`, `SaiWorkspace.tsx`, `rows.tsx` `Loading`; `SaiWorkspace.loading.test.tsx`, `LibraryScreens.test.tsx`
- size: S

### F4 A source list read right after a change can return the list from before it
- severity: medium
- kind: bug
- evidence: `ui/src/lib/runtimeApi/library.ts:91-111` (`sourcesInFlight`)
- problem: overlapping calls share one request, including a call made after a write to refresh the list. Input: the list request is still running when a move or rename finishes and fires `sai:library`. Result: the refresh gets the older answer, and nothing reads again.
- proof: proven. The first read started, the server data changed from `old` to `new` 10 ms later, and the second read returned `['old']` with 1 request sent.
- change: delete the in-flight map once F8 gives the list one owner. If F4 lands first, clear the map in a `sai:library` listener that runs before the readers.
- blast radius: `library.ts`; callers `SaiWorkspace.tsx`, `useLibraryData.ts`, `HomeScreen.tsx`; any test that counts source requests
- size: S

### F5 engine.js is one 1000-line closure doing about ten jobs
- severity: high
- kind: structure
- evidence: `ui/src/features/v84/replica/engine.js:1-1000`, `ui/src/features/v84/replica/engine.d.ts` (hand-written types that nothing checks against the JS), `ui/src/features/v84/weekActions.ts`, `weekLabel.ts`
- problem: the router, history, map model, SVG drawing, label placement, camera, terrain, weekly review and orb share mutable variables (`LV`, `DOC`, `FD`, `FT`, `CSEL`, `FSEL`, `busy`, `cam`). No part can be typed or tested alone, and any fix must first free lines somewhere else. The routes are written out separately in `v84Url`, `v84FromUrl`, `here`, `crumbOf`, `UP` and `DOWN`.
- proof: inferred, except the sizes, which were measured
- change: move it to typed TS modules in `replica/`, one landing each, with behaviour unchanged:
  1. `diff.ts`, `html.ts` (`esc`), `icons.ts`
  2. `orb.ts`: shader and loops (about 531-717)
  3. `routes.ts`: one table giving URL, parent, child and label per route, plus `history.ts` (about 779-957)
  4. `camera.ts` and `transition.ts`: the only owner of `busy`, `tween`, `go`
  5. `mapModel.ts`, `mapDraw.ts`, `labels.ts` (about 183-303)
  6. `sidePanel.ts`, `frontier.ts`, `terrainView.ts`
  7. `weekly.ts` (about 105-164), later a React page like the Library
  `startReplica` stays as the wiring, and `engine.d.ts` shrinks to the exported adapter types in a `.ts` file.
- blast radius: `SaiWorkspace.tsx`, `TopicReview.tsx:21`, 18 test files in `replica/`. Files that name the path: `ui/src/components/components.test.tsx:752`, `ui/src/design/native-controls.allowlist.json`, `sharedClasses.test.ts`, `tokens.lint.test.ts`, and the line baselines in `tests/`
- size: L

### F6 Weekly review and star map decisions do not refresh the Library
- severity: medium
- kind: bug
- evidence: `ui/src/features/v84/SaiWorkspace.tsx:457-480` (`rejectRegion`, `decideLearned`, `placements.moveOut`, `placements.acceptGroup` only call `setReloadData`); compare `library/rows.tsx:81`, which fires `sai:library`
- problem: these four writes change regions or placements, but only the workspace data is read again. The Library tree, sources and proposals stay as they were. Input: accept a new region in the weekly review, then open 檔案庫. Expected wrong result: the sources still show under 未歸屬 until something else fires `sai:library`.
- proof: inferred
- change: have all four fire the same change signal the Library actions use, or call the single `refresh` from F8.
- blast radius: `SaiWorkspace.tsx`; `SaiWorkspace.proposals.test.tsx`, `SaiWorkspace.reload.test.tsx`
- size: S

### F7 One failed poll leaves the organise job stuck on "running"
- severity: medium
- kind: bug
- evidence: `ui/src/features/v84/library/ReorgScreen.tsx:69-81`; the right handling exists at `library/TopicReview.tsx:307-322`
- problem: the next poll is scheduled only when `job` changes. On an error the handler sets a note and leaves `job` alone, so polling ends. The page then shows the run as active, with the start button disabled, after the run has finished.
- proof: proven. The first poll failed once; in the next 4 s there were no more polls (1 in total) and the page still said `RUNNING`, although the stub would have answered `SUCCEEDED`.
- change: extract one `useJobPoll(job, read, { every, onDone })` hook with the TopicReview rule (retry on a network error, stop on 404) and use it in both places.
- blast radius: `ReorgScreen.tsx`, `TopicReview.tsx`; `ReorgScreen.test.tsx`, `TopicReview.test.tsx`
- size: S

### F8 Every Library change re-reads everything, and one request per region
- severity: medium
- kind: perf
- evidence: `SaiWorkspace.tsx` load effect (nine reads) and its `sai:library` listener (`:332`); `library/useLibraryData.ts:39-73` (three reads, then one `/v1/essence` per region); 9 non-test files fire or listen to the event
- problem: two stores hold the source list and both reload on one untyped window event. Renaming one source costs about 11 reads plus one per region, and a new workspace result can also restart the map engine. Confirming ten concepts in a row does that ten times.
- proof: proven for the Library half: one event with 3 regions sent 6 requests (3 fixed, 3 essence). The workspace half is counted from the code.
- change: one `useWorkspaceData` store owns sources, tree, proposals, essences and the world reads, with a typed `changed(kind)` that says what to read again and merges calls within a short window. Add a batch read, `GET /v1/essence?region_ids=…`, to replace the per-region loop.
- blast radius: `SaiWorkspace.tsx`, `useLibraryData.ts`, `useStanding.ts`, `GoogleDriveSource.tsx`, the Library screens; the essence route in `sai/runtime`, and `tests/runtime/http_contract_snapshot.json`
- size: L

### F9 Browser shortcuts also trigger Sai's own shortcuts
- severity: medium
- kind: bug
- evidence: `engine.js:768-773` (only Ctrl/⌘+K is excluded)
- problem: Ctrl+− (browser zoom out) also navigates to the parent page, and Ctrl+= goes to the child page. By the same code Ctrl+R opens the weekly review just before the reload.
- proof: proven for Ctrl+−: on `#/atlas/a` it moved the page to `#/atlas`. The other keys are inferred from the same lines.
- change: return early when `ctrlKey`, `metaKey` or `altKey` is held.
- blast radius: `engine.js`; one new test
- size: S

### F10 A malformed address stops the app from drawing
- severity: medium
- kind: bug
- evidence: `engine.js:801` (`decodeURIComponent` on the whole hash), `:977` (called while starting, inside a React layout effect); no error boundary exists in `ui/src`
- problem: the hash is decoded before it is split, so a stray `%` throws and an encoded `/` inside an id splits the id. Input: `#/library/source/50%`.
- proof: proven that `startReplica` throws `URIError: URI malformed`. That this leaves a blank page is inferred from the missing error boundary.
- change: split first, decode each segment with a fallback to today's page. This belongs in the `routes.ts` table of F5. Add one error boundary around the workspace with a reload button.
- blast radius: `engine.js`, `App.tsx`; route tests in `screens.test.ts`
- size: S

### F11 The orb redraws every frame for as long as the tab is visible
- severity: medium
- kind: perf
- evidence: `engine.js:547-556` (`orbLoop`), `:696-717` (`drawOrbits`, `glLoop`), `:999` (`destroy` releases no WebGL context)
- problem: two animation loops never stop. In every frame `glLoop` runs the shader, queries the document, reads layout (`clientWidth`) and copies to each orb canvas, also when idle and with reduced motion on. Each engine restart creates a new WebGL context and leaves the old one to the garbage collector; browsers cap how many can live.
- proof: inferred. No frame time was measured.
- change: one loop that caches the orb elements, draws once and stops under reduced motion, and runs at a lower rate while idle. Call `WEBGL_lose_context` in `destroy`. Measure in Edge before and after.
- blast radius: `engine.js` (or `orb.ts` after F5); `orb.test.ts`
- size: M

### F12 `Frame` in SaiWorkspace.tsx holds every concern of the workspace
- severity: medium
- kind: structure
- evidence: `ui/src/features/v84/SaiWorkspace.tsx:121-644`
- problem: one component of about 520 lines with roughly 20 states and 15 refs that mirror the latest value for the engine. Loading, the letter, job endings, the orb and the engine adapter are interleaved, so the order of effects matters and is not visible.
- proof: inferred
- change: split into `useWorkspaceData` (F8), `useLetter`, `useOrb` (seen, job endings, state) and `useReplicaEngine` with a pure `buildAdapter(data, lib, actions)`. Remove `onTheme` from the adapter: its only implementation does nothing (`:513`, `engine.d.ts:98`).
- blast radius: `SaiWorkspace.tsx`; the `SaiWorkspace.*.test.tsx` files should pass unchanged
- size: L

### F13 提煉 opens nothing when its preview could not be read
- severity: medium
- kind: bug
- evidence: `ui/src/features/v84/library/SourceScreen.tsx:342-348` (read error ignored), `:378-392` (`openPanel`; the refine error at `:381-384` is ignored too), `:408`, `:440` (both panels need `preview`)
- problem: if the refine preview request fails, the button only sets `open`. Every panel needs `preview`, so the click shows neither a panel nor an error.
- proof: inferred
- change: store the failure, and show the shared error line with a retry when the panel opens without a preview. Report the error of the skipped-source call the same way.
- blast radius: `SourceScreen.tsx`; one new case in `LibraryScreens.test.tsx`
- size: S

### F14 Three of the four star-map depth signals are never recorded
- severity: medium
- kind: dead
- evidence: `ui/src/features/v84/replica/starMetrics.ts:1-6` (`cite`, `confirm`, `crossLink`, 90% of the weight); the only recorder is `engine.js:418` (`openDistrict`); the other kinds appear only in `starMetrics.test.ts`
- problem: the rings labelled 近 · 關係深 to 遠 · 關係淺, and the glow, depend only on how often the person opened a region in this browser. Citing sources or confirming claims has no effect, and the data in `localStorage` is lost with the browser profile.
- proof: proven by search: no non-test code records the other three kinds
- change: derive depth from stored facts the runtime already has (confirmed claims, citations, shared concepts, last activity) and delete the `localStorage` event log. The smaller option is to delete the three unused kinds and rename the ring labels. This changes where regions are drawn.
- blast radius: `starMetrics.ts`, `engine.js:34-40`, `:418`; `starMetrics.test.ts`, screenshot baselines
- size: M

### F15 Prototype leftovers: dead CSS, a second style layer, unused files
- severity: medium
- kind: dead
- evidence and what references each:
  - `replica/replica.css`: at least 105 of 659 lines style only classes that no `.ts`, `.tsx` or `.js` file produces (`tpath`, `tbadge`, `tbc`, `ebeam`, `usrc`, `prov`, `rv`, `qq`, `donegrp`, `slab`, `porb`, `ti`, …). `library/library.css`: 13 lines (`lplace`, `lpath`, `prop`, `pmv`).
  - `replica.css`: 88 selectors are defined twice or more, because a later layer overrides the first (`.v84r #app`, `#side`, `.nav`, `#top`, `.wrap`, `.bridge`).
  - `ui/src/assets/hero.png`, `ui/src/assets/vite.svg`, `ui/public/icons.svg`: no reference in the repository.
  - `ui/UI_IMPLEMENTATION.md`: describes `src/features/cognitive-map/` and `src/lib/api.ts`, which do not exist. `ui/README.md` links to it. `docs/reports/2026-12-18-cleanup-run.md:94` already suggests deleting it.
  - `runtimeLibraryAlias` (`ui/src/lib/runtimeApi/library.ts:292`): no caller in `ui`. The route itself is covered by Python tests.
  - `esc` is written four times: `engine.js:6`, `engine.js:60`, `letter.ts:8`, `todayMoves.ts:8`.
- problem: a reader cannot tell which rule applies, and the CSS file is two thirds of the way to the line cap.
- proof: proven by a script over all UI source, with the classes built from templates (`lv-*`, `st-*`, `ok-*`) checked by hand
- change: delete the dead rules and files, merge each doubled selector into its final value, and use one `esc`. Compare computed styles or screenshots before and after the merge.
- blast radius: `ui/README.md`, `ui/src/design/native-controls.allowlist.json`, `tests/slop_baseline.json`, screenshot baselines
- size: M

## Suggested order
F1, F2, F9 and F10 first: small fixes in `engine.js`. Then F3, F4, F6, F7 and F13. Then F15 to make room, F5 in the seven steps, and F8 with F12.

## Checked and left out
- Direct network calls: only `DataVolumeSwitch.tsx`, which talks to the vite dev server and is on the allowlist.
- Screen state when the id changes: `LibraryScreens.tsx` keys each screen, so a refine result cannot land on another source.
- `ui/vite.fixtures.config.mts` is tracked and used by `.claude/launch.json`. `tsconfig.node.json` includes only `vite.config.ts`, so that file and `playwright.config.ts` are not type-checked; too small to rank.
- Phone-width rules in the CSS were seen and, as asked, not raised.
