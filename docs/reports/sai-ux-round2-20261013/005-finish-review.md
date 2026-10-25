> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-ux-round2-20261013\`

disposition: fix

Inputs: no separate QUALITY BAR card, approved comp, or critique-reference comp supplied; this code-led local extension explicitly requires no new PRODUCT.md, DESIGN.md, concept seed, raster assets, or comp-diff. Unread: captures and source files outside the packet and the sampled primary implementation. Scope: internal visual and source evidence through SAI-UX-005; not Chief Architect review, Owner acceptance, or FINAL PASS.

## persistence

Pass for the supplied extension contract. The persisted surface brief is `.impeccable/surfaces/owledge-universe-knowledgeuniverseapp-tsx-26988b38.md`; it records Operate mode, incumbent graphite identity, bounded Concept-first exploration, and read-only provenance. PRODUCT.md and DESIGN.md are absent; their creation is expressly outside this extension's contract. Comp phases, asset provenance, and concept seeds do not apply. The supplied detector file was read and contains `[]`; no second detector ran.

All ten required captures exist and were opened: `005-final/desktop-en-graph.png`, `desktop-zh-TW-graph.png`, `mobile-en-overview.png`, `mobile-zh-TW-overview.png`, `mobile-en-graph.png`, `desktop-en-source-video.png`, `mobile-zh-TW-opposing-claim.png`, `desktop-en-seed-mismatch.png`, plus `002-final/desktop-en-expanded-normal.png` and `mobile-en-expanded-reduced.png`. Desktop captures are 1440 × 1000; mobile captures are 390 × 844. They show the named states without failed rendering or blank loading regions. Graph, source, claim, and mismatch detail captures intentionally show scrolled task states rather than claiming full-page document-top coverage.

Sampled source: `RelationshipExplorer.tsx`, `relationship-explorer.css`, `ConceptWorkspace.tsx`, `KnowledgeUniverseApp.tsx`, `KnowledgeInspector.tsx`, and the inspector/type/focus rules in `knowledge-universe.css`. Interaction behavior is inferred only where visible source supports it; this review did not run the browser or repeat functional QA.

## fidelity

| Element or promise | Classification | Evidence |
|---|---|---|
| TYPE | match | The extension inherits the incumbent sans typography, restrained weights, readable source measure, and small monospace record identities. English and Traditional Chinese titles and controls wrap within their containers. This is an Operate extension, so a replacement display face is not owed. |
| MATERIAL | match | The 3D overview remains the spatial layer; Concept depth uses a flat vector graph and factual reading pane. No imitation physical material or missing raster plate is present. |
| GROUND | match | The captured shell retains the brief's near-black graphite field and quiet cool separators. Graph selection and controls remain restrained; they do not introduce a replacement visual world. |
| THESIS: selection earns an inspector | match | WORLD-UI-002 desktop disclosure leads the object rail; mobile disclosure appears before the object list and shows an explicit Close control, selected record facts, and visible keyboard focus in the reduced-motion capture. |
| Selected-record heading treatment | contradicted | Both WORLD-UI-002 captures place the all-caps `DOMAIN · QUICK LOOK` label above the record title. `KnowledgeInspector.tsx` renders it as `ku-inspector__type` immediately before `h2`. This is the craft floor's banned kicker/eyebrow treatment. |
| Inspector action icon treatment | contradicted | `KnowledgeInspector.tsx` uses literal `−`/`+`, `→`, and `↗` spans for toggle, enter, and review actions. The Close glyph is visible in both required inspector captures. The craft floor requires a consistent authored/library icon system; the adjacent explorer already uses Lucide. |
| STORY: Concept → relation/Claim → Evidence → Source | match | Desktop graph capture pairs a small selected neighborhood with recorded Claims and Sources; the mobile claim capture exposes stance and matching attribution; the source capture presents a labeled synthetic transcript. The sampled detail panes preserve record inspection rather than authoring. |
| FIRST VIEWPORT: optional bounded relationship workspace | match | Desktop search and filters precede graph and adjacent detail; counts and one/two-hop controls are visible. The workspace stays on the existing `/knowledge` route and retains breadcrumb orientation. |
| Mobile graph/list composition | adaptation | The surface brief requires a mobile inspection path, and its graph is optional. Source defaults the mobile graph closed, preserves the DOM list, and exposes Show/Hide graph. The supplied mobile graph overview is deliberately scaled; the list remains the readable alternative. |
| Truth and provenance boundaries | match | MOCK labeling is prominent at dataset entry and throughout synthetic records and source material. The graph note states that arrows retain recorded direction while position and line style do not measure certainty. Missing endpoints and mismatched evidence are explicitly surfaced in the seed-mismatch capture. Source association is expressly separated from confirmation and authority. |
| Keyboard, reduced motion, and touch mechanics | match at source/capture scope | Controls have labels, pressed/expanded states, 44px minimum sizes, and visible focus rules; source supplies controlled graph selection callbacks and localized graph keyboard descriptions. Explicit inspector opening moves focus into details, collapse restores it, and reduced-motion CSS disables transitions and smooth scrolling. This is source evidence plus the inspector focus capture, not independent end-to-end interaction certification. |
| FORM | match | The persisted local code-led extension is corroborated by integration inside ConceptWorkspace and the existing Knowledge shell. The packet explicitly exempts a new concept seed; no seed-roll finding applies. |

## ceiling

Reached for the incumbent Operate extension's composition: restrained type, flat separators, bounded neighborhood, parallel graph/list access, and readable provenance. No native device class applies to this web build. No separate quality card was supplied, so no stronger new-world ceiling is asserted; the two craft-floor findings below remain open.

## material_fixes

1. Craft floor / selected-record hierarchy: remove the `DOMAIN · QUICK LOOK` eyebrow from `KnowledgeInspector.tsx`; retain the record type as a labeled factual row in the expanded details so classification stays available without preceding the title as a kicker.
2. Craft floor / icon consistency: replace the inspector's literal `−`/`+`, `→`, and `↗` action spans with the corresponding Lucide icons, using one size and stroke weight and preserving the existing accessible labels and focus behavior.

## keep

Keep exact selected-record disclosure, the existing 3D-to-2D depth transition, bounded read-only graph/list parity, bilingual wrapping, explicit MOCK boundaries, and the separation of association, attribution, certainty, and source authority.

## verdict

Fix-only verdict pass, 2026-10-13. Authoritative post-fix captures are `evidence/002-visual-final/desktop-en-expanded-normal.png` (1440 × 1000) and `evidence/002-visual-final/mobile-en-expanded-reduced.png` (390 × 844). Both were opened and are valid; the original `002-final` captures and original `disposition: fix` findings above remain historical evidence. Only these captures and `KnowledgeInspector.tsx` were inspected for this pass. No browser, second detector, or wider defect hunt ran.

1. **Resolved — inspector eyebrow.** Neither new capture places `DOMAIN · QUICK LOOK` above the selected-record title. Both display `Record type` / `Domain` as a factual row inside expanded details. The sampled source places the localized `inspector.kind` row there and keeps the heading, accessible region association, and focus behavior.
2. **Resolved — inspector action icons.** Both new captures show the Close control with the Lucide chevron. Source uses `ChevronUp` / `ChevronDown`, `ArrowRight`, and `ArrowUpRight`, all at 16px and hidden from assistive technology; control labels and focus logic remain intact. Enter/review icons are confirmed at source scope because those actions are not applicable to the captured Personal World Domain.

Introduced regressions observed in the scored fixes: none.

## remaining

Clear for the two scored material fixes. This ship verdict covers those fixes only, within internal visual and source review; it is not a new whole-surface review, Chief Architect review, Owner acceptance, or FINAL PASS.

disposition: ship
