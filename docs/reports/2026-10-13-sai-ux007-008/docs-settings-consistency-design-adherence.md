> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# Docs and Settings consistency design adherence

Independent documentation pass, 2026-10-13. **The six-file correction extends the incumbent Home/006 world through shared geometry and semantic colors.** This is a bounded response to Docs/Settings inconsistency and graph presentation, not a new product capability or replacement visual system. Keep Review; no Owner Product PASS, Chief Architect FINAL PASS or Done is granted.

## Authority and method

Read AGENTS.md and Impeccable `reference/document.md`; existing Home/006, pinned surface briefs and canonical SPEC supply the authority. Root PRODUCT.md and DESIGN.md are absent on purpose in this bounded code-led extension. No global design document, new identity or speculative token sidecar is created. Read all six current files and complete diffs against `ui/node_modules/.cache/docs-settings-consistency-baseline/manifest.json` and its saved files, the fresh finish review and actual final result JSONs. This documenter writes only this report; the parent owns execution tracking and delivery.

## Durable shared rules observed in source

`surface-shell.css` now defines named route geometry variables. Docs and Settings both carry `sai-surface-layout` and consume the same values; per-page CSS no longer sets its own content widths, gutters or title scales. These are shared rules for the implemented reading/settings surfaces, not prescriptions for every Home or Knowledge scene.

| Role | Desktop | At or below 700px |
|---|---|---|
| Page bounds | Centered, width 100%, maximum 1160px; border-box | Same width model |
| Page padding | 26px 40px 56px | 18px 20px 40px |
| Tabs | Minimum 44px height, 8px radius; 13px text; 10px 12px padding; 12px gap | Same minimum height/radius; 12px text; 10px 6px padding; zero gap |
| Navigation separation | Hairline divider; 12px below tabs; 38px after navigation | Same divider/padding; 30px after navigation |
| Main heading | 32px, weight 500, tracking -.025em, line-height 1.4, bottom margin 18px | 28px with same remaining attributes |

Plain text Settings tabs now match Docs' navigation language. Their category IDs, query URLs, selected-section derivation and `aria-current` remain intact; icons and redundant grouping wrappers were presentation only. Selected tabs use incumbent soft cognition text and a 12% cognition tint; inherited body type, near-black ground, thin rules and Home rail/dock remain. Settings lead now follows Docs' 62ch/17px/1.9 reading introduction, rather than a separate title/lead scale. This is same-product alignment, not copied branding from an external reference.

On mobile, Docs Sources uses existing Lucide `MoreHorizontal` in a 44px summary control to preserve the tab row. The localized accessible label and visually hidden text remain; the icon is decorative. Canonical source links, extra destinations, native disclosure and Escape close/return focus handler retain their existing implementation. Desktop retains the textual source label. The earlier removal of redundant reading-guide/context navigation remains; source-mode file headings and provenance continue to identify authority.

Architecture canvas/node ground and text/rules use incumbent Sai variables. Verified dots use confirmed, partial/unverified use attention, prototype uses knowledge, and planned/not-implemented use secondary text. Active connections/selection use cognition; feedback uses attention. Status words remain alongside colors. Node opacity is now 1 regardless of selection, so unselected nodes no longer fade to 0.42. **Opaque/readable is not a claim that every node fits the mobile viewport.**

Graph identity, stage membership, topology/LINKS, positions/layout calculation, selected-ID handling, source/state status derivation, fitView and zoom bounds retain their existing code. No node status is upgraded by color or selection. The unchanged mode name `live` still denotes recorded CURRENT_STATE, with the visible no-live-telemetry disclosure.

## Exact boundaries and evidence

The six-file diffs cover shared shell CSS, DocsShell, reading CSS, ProviderKeysPage navigation, premium Settings CSS and ArchitectureGraph presentation. ProviderKeysPage's permission/read/write handlers, Runtime integration and credential workflows are untouched by its navigation diff. No canonical text, API payload, provider route, permission contract, secret handling, real data or backend implementation is changed by this correction. The root's broader preservation/log sequence remains a separate executor responsibility.

Read `evidence/docs-settings-consistency/result.json`: **192 checks PASS**, actual Edge SPA, API MOCK, mobile viewport emulation, zh-TW/en, keyboard and reduced motion. Its six contexts span 1191/1440/390 widths and verify shared geometry/type/tab attributes and interactions. Read completed `docs-settings-docs-regression/qa-results.json`: **178/178 PASS**; `docs-settings-settings-regression/qa-results.json`: **180/180 PASS**, zero failures. These are supplied executed browser gates read by this documenter, not independently rerun gates or user-study scores.

Read `docs-settings-consistency-finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux007-008/docs-settings-consistency-finish-review.md）: **disposition ship** for this corrective scope after independent inspection of all six diffs and 18 valid named captures. Its build/regression pending wording records earlier review timing; the completed regression results are separately recorded above. This documenter visually sampled `1440-en-settings.png` and `390-zh-TW-docs.png`, confirming plain Settings tabs and mobile Sources affordance in the inherited frame; it does not claim to have inspected all 18 images. Executor supplies TypeScript/build PASS (1.52s), scoped oxlint clean and valid layout-detector `[]`; these commands were not rerun here. An earlier wrong-working-directory detector invocation had no valid project access and is discarded as acceptance evidence, rather than reported as a clean scan.

Inherited mobile graph clipping/small initial framing and implementation-oriented technical footer copy remain visible limitations. They are **not canonized as desirable shared design rules**, approved as a mobile graph redesign or silently solved by color consistency. Existing Settings consequence stripes and disclosure glyphs likewise do not become global requirements. This review supplies no new whole-page score, physical-device/screen-reader certification, normal-motion or WebGL readiness conclusion, real provider connectivity or Owner Runtime proof. The parent owns state/log updates, validation and Notion delivery; human acceptance remains outstanding.

## Inspected source fingerprints

SHA-256 values freeze the six final source files at this pass; a later change to a file means inspecting it again.

| Source | SHA-256 |
|---|---|
| `ui/src/components/surface-shell.css` | `21a95feeaaa4a20631847b6ac737e232979fa318a6a66995d9b20cb2834ac452` |
| `ui/src/features/docs/DocsShell.tsx` | `1dc0878991e90c5a841bd237657471e2ede94e0f19d8b6be792c9efd0eb6eb99` |
| `ui/src/features/docs/reading.css` | `f4b8feaa256ef390bd00fa67bfad15757ab0955e736b6c39eff2580ea3770490` |
| `ui/src/features/settings/ProviderKeysPage.tsx` | `6af14956bd0e6f521f266098512b7e8681c3b39b3b867f77c19df675bbada90a` |
| `ui/src/features/settings/premium-settings.css` | `5bba77cdd6ba607afb866460249b99ba9c720b8258323364c927b30e3ca398bd` |
| `ui/src/features/docs/components/ArchitectureGraph.tsx` | `7095ca2fd77107cdb4053a52508968ff83565f81534a947c245180ff53705ee4` |
