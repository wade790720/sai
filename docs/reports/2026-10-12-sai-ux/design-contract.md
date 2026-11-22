> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# SAI-UX-001: Design contract and selection

Date: 2026-10-12 (Asia/Taipei). Executor artifact, not canonical machine truth.

Scope: compare two compositions for the existing Sai Home and Contextual HUD. The interactive artifact is `design-comparison.html`（已封存：reports-evidence-archive/2026-10-12-sai-ux/design-comparison.html）. Every scene is labelled **STATIC DESIGN**. Conversation text and event sequences are illustrative. The Knowledge scene is labelled **STATIC DIAGRAM** and does not assert real knowledge, relation strength, module execution, or growth. A raster capture of the incumbent Core is reused; no second live Core, renderer, or state model exists in this artifact.

## Existing implementation inspected

- `AGENTS.md`, `docs/source/SPEC.yaml` (UI, runtime_circuit), `docs/source/CURRENT_STATE.json`, recent `LOG.jsonl`, and the Core Charter.
- `ui/src/features/home/SaiHome.tsx` owns the runtime interaction and one `SaiPresence`.
- `SaiPresence.tsx` mounts the existing `SaiCore` exactly once. Its comment explicitly requires continuity of WebGL context and eased parameters between conversation modes.
- `conversationMode.ts`: compact / expanded / full are presentation state. Idle derives from having no messages.
- `conversationOwnership.ts`: `ConversationLifecycle` protects response ownership across send, adoption of a new thread, and navigation. Presentation changes must preserve it.
- `coreStateParams.ts`: one state-to-parameter table. No simulated state machine is added.
- `home.css`, `design/tokens.css`, `ConversationSurface.tsx`, `ConversationHeader.tsx`, and `cognitiveViewModel.ts` establish the incumbent composition and presentation layer.
- `SPEC.runtime_circuit`: only observable facts from RuntimeEvents / CognitionJob; unknown fields omitted; trace is not architecture and never reveals prompts, answers, private context, or hidden thinking.

The local baseline contains owner changes in canonical docs, the runtime reset guard, generated bundles, and an added test. This report adds new files only and does not overwrite those changes. The root executor preserves the baseline manifest and owns canonical logging.

## Visual direction

Ambient Intelligence + Calm Cognitive Workspace + Contextual HUD. Operate mode. Graphite surface, soft off-white text, restrained violet cognition and blue knowledge. Retain Sai's existing Core material, existing font stack, localized presentation, and non-anthropomorphic identity. Core is a continuous presence, not a face, assistant avatar, second orb, or dashboard metric.

Hierarchy at idle: Core → one invitation → reachable input. No invented growth counts, monitoring cards, status dashboard, or artificial module activity. Hierarchy during a turn: visible response space → one current-step HUD summary → optional event details. Effects express actual state; no theatrical progress or hidden-thought narration.

## Equal-density comparison

Both alternatives contain exactly the same visible content and controls in each scene. They use the same raster Core asset, same zh-TW/en copy, same sample question, same default collapsed HUD, same timeline sample, same Knowledge schematic, and same navigation. Only arrangement differs. Controls allow direct switching between A / B, Idle / Working / Exploring Knowledge, and zh-TW / en. Query parameters preserve the chosen view for repeatable screenshot capture.

| Scene | A: centered presence | B: offset workspace |
|---|---|---|
| Idle | Existing Core above an invitation and input, within one area of attention | Invitation and input on the left, Core on the right; mobile stacks |
| Working | Existing left Core with summary HUD; right conversation | Left conversation; right Core with the same summary HUD |
| Exploring Knowledge | Existing Core left; schematic of preserved Knowledge entry right | Knowledge entry schematic left; Core right |

## Selection: A

Choose **option A, centered presence with input within reach**, with chat beside the same Core and DOM HUD summary → timeline → optional 3D. The user authorized autonomous comparison and selection. The root executor performs the internal artifact inspection before starting production implementation; this is not a new Owner approval gate.

| Objective gate | A | B |
|---|---|---|
| Reuses existing Core side in conversation | Yes | Reverses it |
| Retains existing stage modes and persistent Core host | Direct extension | Requires more position inversion rules |
| Input and initial purpose are close in the visual hierarchy | Yes | Yes |
| Default information density stays calm | Yes | Yes |
| Mobile adaptation follows existing Core-above-sheet direction | Yes | Changes desktop order and then restacks |
| Rollback affects mostly CSS / presentation components | Yes | Larger positioning and focus-order regression surface |

A wins by reducing layout and transition risk while meeting the same cognitive purpose. B is a credible alternative rather than an intentionally weaker design: it better resembles a stable work desk, but its desktop reversal introduces extra reflow and focus-order cases without adding necessary capability. Lower implementation risk, continuity of Sai identity, and reversibility decide the selection.

## State wireframes and production mapping

### Idle

Header / existing route navigation.

Same `SaiPresence` at the center. Localized invitation below it. Input follows in normal, reachable layout. Optional Knowledge entry is quiet text. No execution HUD when there is no trace.

### Working

Same `SaiPresence` moves through CSS to the left on desktop or above the conversation on mobile. Its state label derives from existing actual request/state logic. A DOM summary communicates one known current step. Expand to a chronological, accessible list of proven steps. Optional 3D uses the same existing trace presentation, mounts on demand, and has DOM fallback. Conversation stays beside the presence; changing reading mode changes presentation only.

### Answered

Keep the actual answer and run outcome. Preserve provider fallback/error/history-integrity distinctions. The HUD can show the completed turn only from real events; a response does not imply a cognition job succeeded. A post-answer job remains independently pending / succeeded / failed according to its actual status. Do not paint `outcome` merely because the UI timer elapsed.

### Exploring Knowledge

Preserve the existing `/knowledge` route and its depth-graded Knowledge Observatory. The report shows only a schematic to test composition. Production must not duplicate Knowledge Lens inside Home, implement WORLD-UI-002, reinterpret trust, or imply knowledge growth from visiting a page.

### Unknown, disconnected, error, replay

Unknown remains unknown. Disconnected / failed status receives explicit text and useful recovery without synthetic progress. A trace replay identifies itself as replay. Loaded history is tied to the selected turn, and incomplete history cannot be described as proof that no context was used.

## Component impact list

| Component / file | Intended presentation change | Contracts retained |
|---|---|---|
| `SaiHome.tsx` | Compose ambient header, idle input and contextual HUD | Existing submit, thread history, ownership, API, trace source |
| `SaiPresence.tsx` | Layout and restrained state text | One existing `SaiCore` instance and state table |
| `home.css` | Graphite/off-white hierarchy, input proximity, desktop/mobile mode layout | Existing route and same DOM ownership |
| `ConversationComposer.tsx` | Readable 16px mobile input, real loading/error states, usable send target | Submit semantics, attachment and research controls |
| `ConversationHeader.tsx` / `ConversationSurface.tsx` | Clear mode labels and reversible reading focus | compact / expanded / full presentation-only state |
| Existing runtime trace presentation | DOM summary / timeline plus optional existing 3D | Module registry, event ordering, safe facts, one data source |
| zh-TW / en presentation resources | New localized UI text, accessible names | Canonical backend field names and stable IDs |

No backend, provider policy, Knowledge/Source Trust, Personal World governance, data reset, dependency, new renderer, or architecture replacement is required.

## Performance and accessibility contract

- Core stays the existing single instance. Avoid a second canvas or new WebGL material.
- Default HUD is DOM. Trace 3D costs nothing until requested; hiding an optional mounted canvas is insufficient if its render loop continues.
- Preserve hidden-tab pause; avoid unnecessary post-terminal polls. New presentation must not add a trace store or duplicate job poller.
- Interactive targets are at least 44px where feasible; mobile input is at least 16px. Text contrast uses off-white / readable secondary text against graphite.
- Keyboard can reach composer, send, conversation modes, HUD summary, timeline details, and optional view. Focus remains visible. Expansion uses native `details` or equivalent `aria-expanded` / `aria-controls` semantics.
- Reduced motion suppresses decorative movement and position animation. State remains readable through text and structure, not color or motion alone.
- zh-TW / en provide copy and accessible labels; machine IDs remain canonical. Long English labels must wrap without horizontal overflow.
- At 375px and short viewports, normal document flow or an explicit safe stack keeps input and current status reachable. Use safe-area padding; verify focus and virtual-keyboard resize behavior as far as the available browser permits.
- This comparison has no runtime connections, network calls, generated model output, external font loading, new dependencies, or animated fake state. Static Core is a screenshot.

## Verification gate and evidence

Artifact verification is owned jointly with the browser QA executor. Required captures: A and B in all three scenes at desktop and mobile, zh-TW and representative en views, collapsed/expanded HUD, keyboard focus, reduced motion, and before-home baseline. Screenshot filenames and measured results are recorded in the executor evidence pack rather than invented here.

This design contract is a plan and artifact. It does not claim production implementation or FINAL PASS. It proceeds to production only after the root executor inspects the rendered A/B comparison, confirms equal density, and records its internal choice. SAI-UX-001 may enter Review; only Chief Architect and Owner acceptance can close the later gates.

## Rollback

Revert only files introduced or edited for these UX tasks against the preserved session baseline. Retain all pre-existing owner changes. Presentation remains isolated to Home / contextual trace components and locale additions. Do not reset working tree, restore from an older remote checkout, touch the owner Runtime on :8787, delete real data, commit, or push. Removing the report itself does not change product behavior.

## Explicit scope boundary

SAI-UX-001 → SAI-UX-002 → SAI-UX-003 only. WORLD-UI-002, SAI-UX-005, and SAI-UX-004 are excluded. No Graphify, Graphiti, OpenJarvis, MiroFish, data reset, provider-policy change, hidden-thought display, or invented growth. Canonical CURRENT_STATE / LOG updates and Notion Executor Reports belong to the root executor after actual verification.
