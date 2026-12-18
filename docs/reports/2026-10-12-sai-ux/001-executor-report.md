> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# SAI-UX-001 Executor Report

2026-10-12 · Local Codex/ChatGPT Work executor · Product acceptance pending.

## Source and preservation

Task entry: Notion SAI-UX-EPIC-001 and its 001/002/003 children. The executor read the local AGENTS, canonical SPEC/CURRENT_STATE/DECISIONS, relevant LOG, ROADMAP/OPEN_QUESTIONS, Core Charter and incumbent source. Local main and read-only remote main both resolve to `52f45eaafa20f6d20be1023e279a02242436477c`. The local working tree includes an earlier reset-related backend guard, its untracked test and documentation/generated changes. Exact initial copies are in ignored `ui/node_modules/.cache/sai-ux-backup`; hashes are in `evidence/baseline-preservation-manifest.json`. The executor ran no reset, owner Runtime operation, commit, push, fetch or pull.

## Baseline findings

Desktop 1440×1000 and mobile browser 390×844 captures are `evidence/before-desktop-zh-TW.png` and `evidence/before-mobile-zh-TW.png`. Baseline recording is in `evidence/baseline-videos/`. They come from the local UI with a scratch Runtime on :8791. The baseline model output is labeled MOCK.

The mobile input shares a row with attachment/Research controls and is squeezed into a narrow column. The input is distant from the Core/greeting on desktop. Navigation and placeholder contrast are low. The existing single mounted SaiPresence/SaiCore, composer behavior, ConversationLifecycle, attachments, citations, Research and three modes are valuable and must be retained. A wide expanded RuntimeCircuit substitutes an aria-hidden 3D view for DOM facts; its mobile CSS hides expansion controls and most rows. Missing background metadata can be presented as zero, and an old asynchronous trace read can replace a newer turn. These are scoped presentation/truthfulness defects to repair in 003.

## Comparable directions and selection

See `design-comparison.html`（已封存：reports-evidence-archive/2026-10-12-sai-ux/design-comparison.html） and `design-contract.md`: both compositions use identical content density in Idle, Working and Exploring Knowledge. All sample views are labeled STATIC DESIGN, with no claimed live execution.

| Criterion | A: Centered calm presence | B: Offset cognitive desk |
|---|---|---|
| Idle | Existing Core centered; input within reach | Core offset; left-aligned input |
| Working | Existing companion panel; one summary then readable timeline | Desk column adjacent to work area |
| Knowledge exploration | Preserve existing Knowledge view and navigation | Reframe access as a desk edge |
| State continuity | Extends current stage and mode geometry | More composition changes across modes |
| Mobile | Full-width writing row, tool row below, readable sheet | More breakpoint-dependent repositioning |
| Reversibility | Scoped CSS and existing presentation components | Larger layout coordination surface |

Select A against the Owner's pinned Ambient Intelligence + Calm Cognitive Workspace and minimal Idle. It preserves the current single Core and all runtime/data contracts, resolves the observed writing defect and minimizes layout risk. B remains available as a documented alternative. This is an Executor internal design choice, not Owner Product PASS or an architecture change.

## Implementation contract for002/003

Graphite surfaces and off-white text inherit Sai's established violet/blue semantic palette. Scope new contrast tokens to Home; preserve other lenses. Idle carries no unused HUD. Focus gives subtle material feedback without a new semantic Runtime state. Answered labels require a recorded response; ordinary answers do not imply outcome capture or knowledge growth. Core remains mounted across compact/expanded/full and pauses when concealed or the document is hidden. Idle/reduced-motion render on demand. Composer retains IME, Enter/Shift+Enter/touch, delivery idempotency, attachments/consent and Research semantics. HUD defaults to a factual summary, then an accessible DOM timeline with attempts/failure codes, then optional existing 3D diagnostics. Unknown fields stay unknown. Background work is separate from answer waiting.

## Engineering baseline

See `evidence/001-engineering.json`: lint exit 0 (existing warnings), TypeScript exit 0, Vite production build exit 0, canonical validation PASS. Targeted pytest baseline had 40 passes and one OS loopback socket refusal; rerunning that HTTP test with approved process permissions passed without weakening test-isolation guards. The large build chunks were already in the baseline. Baseline browser capture reported no page errors. Design artifacts require their own responsive/bilingual/keyboard/reduced-motion inspection before the 002 gate; subsequent reports retain the evidence and any repairs.

## Rollback and review boundary

001 changes no production UI. To reverse it, remove only the newly authored report and design artifacts, and keep earlier dirty files and logs. Later UI rollback must restore only this session's UI changes from the initial ignored copies, never reset the checkout or rewrite log history. Independent Chief Architect and Owner visual/product acceptance are still required after 003. WORLD-UI-002, SAI-UX-005 and 004 stay out of scope.

## Internal gate recorded

Root inspected rendered A Idle/Working desktop and A Idle mobile. `evidence/001-browser-gate.json` contains the full A/B × three scenes × two locales × two viewport matrix (24 static captures), reduced-motion observation and baseline keyboard checks; no page errors or horizontal overflow in the comparison. The old mobile composer failed a fill operation because it was effectively invisible: recorded as a baseline defect, not a passing interaction. It is a specific 002 repair requirement. The executor selected A, and the internal design gate permits 002. This report and the static proposal are ready for Review, with product acceptance still pending.

Failure history: one baseline HTTP test needed approved process permissions; one unprivileged Edge capture launch failed at Windows sandbox pipe/profile setup and was replaced by the approved QA launch. Automatic approval rejected a cloud-provider launch because the initial Chinese reply was interpreted as prohibiting a switch; it did not execute. Owner subsequently explicitly authorized Groq/Qwen APIs for bounded synthetic-text acceptance. No credential or media upload is included in this report. Files remain local; Notion contains their paths and findings, not externally uploaded screenshots.
