> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# SAI-UX-007 design adherence

Independent documenter inspection: 2026-10-13. **Adheres to the bounded existing-world direction.** This records the implemented Docs surface and its evidence limits; it does not establish a new global design system or grant Owner Product PASS, Chief Architect FINAL PASS, deployment approval or Done.

## Authority and method

Read the local Docs surface brief and impeccable `reference/document.md`, then inspected the final shared shell, reading styles, navigation, reading-state utilities, Mermaid renderer and all nine retained Docs views. The document workflow is adapted to the explicit existing-world scope: PRODUCT.md and root DESIGN.md are absent, but Home/006 is the established visual authority. No replacement identity, speculative token catalogue, sidecar or global design contract is created here. The existing Knowledge brief remains outside this document's mutation scope. Missing reference HTML supplies no visual authority; the recorded structural guidance in the brief is the applicable direction.

Compared current files and parsed generated bundle values with the frozen backup at `ui/node_modules/.cache/sai-premium-baseline/`, identified by the report's `baseline.json` (HEAD `9dd0e8ea14a981fe5299ffa3efbd3b8a2a7f39ef`). Independent hash comparison of its 95 tracked files in canonical source, Handbook, Home, Docs and design directories found changes only in the eleven existing Docs TSX files. New files are recorded separately in the manifest below. Current `spec`, `state`, `decisions`, `log` and `handbook` bundle values equal their frozen baseline counterparts; the log contains 174 complete parsed entries. This is a comparison with the local baseline, not certification of remote repository freshness.

## Inherited identity

`SaiSurfaceShell.tsx` imports the existing design tokens, `home.css` and `homeUx.css`, and renders actual Home rail, body, topbar, brand and language-control classes. The effective dark ground (`#0b0d12`), warm text (`#eeede9`), secondary text (`#b7b8c3`), muted text (`#9496a6`), Inter stack and violet cognition/focus tokens therefore derive from incumbent sources. The local shared-shell accent aliases use the existing cognition token. Reading CSS adds role-specific dimensions and color mixes of inherited tokens; its black menu shadow is depth treatment, not a new brand palette. Mermaid obtains the same effective tokens through computed styles.

The shell retains Home's desktop rail and mobile navigation grammar, selection, scrollbar and focus treatment. It adds a visible-on-focus skip link, scroll containment and reduced-motion suppression for its surface. No decorative raster, display font or new decorative motion is introduced by these files. Screenshots remain evidence artifacts, with no shipping-raster provenance claim required.

## Per-surface adaptations and boundaries

| Implemented adaptation | Source basis and reason |
|---|---|
| Three reading links plus source disclosure | `DocsShell.tsx` prioritizes understanding, architecture and recorded progress; filenames and additional legacy destinations remain in the source menu. This meets the four-area direction without promoting all technical records into equal first-visit choices. |
| Journey default; retained reference alternative | `ReadingOverview.tsx` supplies one primary original Handbook entry and three quieter paths. `?layout=reference` exposes the same appendix in a desktop right column, stacking below at 900px. This changes emphasis and composition within the same identity. |
| Quiet technical appendix | Landing source disclosure is closed by default. Each of the four complete parsed sources is also a source-menu link. Native disclosure plus a link gives explicit access without replacing original routes. |
| Deliberate reading layout | `HandbookView.tsx` uses chapter and section disclosures, native links and previous/next chapter navigation. Reading style sets 72ch maximum measure, 16px body and 1.95 line-height, with 48px before second-level headings. At 700px, content padding becomes 20px and title scale 28px. These are reading-specific adaptations, not global layout mandates. |
| Complete original bodies | The renderer consumes `page.body` directly and exposes that same string in the original-text disclosure. Stable heading IDs are presentation metadata; original Markdown is not rewritten. Tables, code and Mermaid source have locally scrollable containers. |
| Context continuity | `readingContext.ts` saves route/search reading positions in sessionStorage, keeps at most 40 stored positions and honors section hashes. `useReadingChoice.ts` retains principle, decision and state-filter choices in sessionStorage. No canonical record, settings value or document body is persisted by these helpers. |
| Recorded-state presentation | State labels and footer explicitly say implementation snapshot and not live Runtime telemetry. Architecture presents SPEC versus CURRENT_STATE; its internal `live` mode name selects bundle state, not a live connection. |

`App.tsx` retains `/docs` and the eight existing subroutes: handbook (including `:pageId`), architecture, spec, development, learning, decisions, state and packages. `?view=system` retains the original overview as a secondary view. The `/map` link remains a navigation to the existing architecture lens, not a fourth architecture implementation.

`docs/source/SPEC.yaml` remains authoritative. This portal reads the generated bundle; raw modes serialize its full parsed values with `JSON.stringify`, so YAML comments, original YAML/JSONL formatting and byte identity are not promised. Both locales explicitly disclose that distinction. Narrative provenance and original zh-TW document language are also labelled, including in the English interface. Raw source destinations retain a published GitHub link, but this inspection does not assert that remote branch content equals the local bundle. The footer uses the recorded CURRENT_STATE update date; it is not a live freshness measurement.

## Remaining inherited drift

The scoped refinement does not erase all older appendix styling. Globally imported `docs.css` remains byte-identical to its baseline and still contains prior Docs-specific ink, environment and status colors. `reading.css` overrides the prominent reading surfaces and badges, but older secondary components can still carry legacy detail. Development chart ticks (`#8AA0A8`) and tooltip ground (`#0B1010`) are confirmed in the frozen baseline as well as current source. These are inherited technical-view exceptions, not newly chosen identity tokens. Architecture retains technical implementation/export prose. No unrelated drift repair is attempted.

Complete-source access does not make every summary view exhaustive: the retained overview shows ten systems and five recent entries; Development's visual list shows forty entries after filtering. Full parsed records remain available in raw source mode. Development, Learning, Packages and architecture mode still use component-local choices rather than the new session-storage helper. The supplied context-restoration gate therefore supports its tested principle/detail and reading tasks, not universal persistence of every control. The English interface intentionally retains explicitly labelled Chinese source text; it does not claim translated canonical content.

## Evidence and verdict limits

Read the actual final `evidence/007-gate/qa-results.json`: 178 checks, zero failed checks, across desktop/mobile and zh-TW/en contexts. Its tested claims include exact effective Home tokens, route preservation, two same-brand layouts, original Handbook bodies, full raw bundle values, keyboard table scroll on mobile, focus, no page overflow and tested Back/refresh/Forward reading continuity. These are supplied scripted results, not a rerun by this documenter. Read the independent `007-finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux007-008/007-finish-review.md）: six weighted dimensions total **88.10/100**, disposition **ship**, scoped hard gates pass. That score is an internal heuristic, not user research or measured task success with participants.

This documenter independently inspected source and baseline equality; did not launch a browser, inspect every screenshot, rerun the detector/build/lint/i18n, inject Mermaid failures, access Owner data, invoke real providers or connect to Runtime. The reviewer separately records inspection of twenty final captures at 1440×1000 and 390×844, all explicitly MOCK. No physical handset, full assistive-technology audit, user research or live Runtime verification is established for 007. Mermaid's loading/error/source-fallback branches exist in source; the supplied gate proves successful rendering rather than an injected error. The shared shell must be rechecked after 008 because Settings uses it too.

**Documented outcome.** Source adherence supports the independent bounded 007 ship gate and progression to 008. The work remains in Review until the separate required owner/architect and delivery steps are satisfied. The parent engineering workflow owns canonical CURRENT_STATE/log updates and validation; this independent documentation pass writes only this report.

## Source fingerprint for the 008 recheck

SHA-256 values below freeze inspected bytes at this documentation pass. Recompute after 008; a mismatch requires review of the changed shared or Docs source and applicable 007 regression evidence before carrying this adherence result forward.

| Source | SHA-256 |
|---|---|
| `ui/src/components/SaiSurfaceShell.tsx` | `a6f040242135ef0fb64f7ea250a079ad09a465c73dffd6668f5d647c28a3cbdd` |
| `ui/src/components/surface-shell.css` | `55f1d74ff62547cebeff00b92fc439a83a619de8a35cb69bfe95864222552b40` |
| `ui/src/features/home/home.css` | `2865ddf76520304ff7fe29fde476c2c4eda0ad2635ac7ca2399504b6bb6fd2b3` |
| `ui/src/features/home/homeUx.css` | `5853ca27808411362dcf18fe155be3e1385ef9ccde97cb6d71c427abeceeb9e7` |
| `ui/src/design/tokens.css` | `f4713fd3a58d821b6248c6240e6dc1a0d9f3d0c949692a58211f1eedb0e61a46` |
| `ui/src/App.tsx` | `2b6c8cac4aac84a631f6381d3455e66ad01837c3cbc53e11ba3a4959ef011a0c` |
| `ui/src/index.css` | `9e3a99f5810615dea74704c73aea793b549cb04ea2abd52391c6994dce6c8ce0` |
| `ui/src/locales/en/docs.json` | `a65e259e5009e36638e59992605e4687f8eaf484e5c00c8b576fc66bc794e9ad` |
| `ui/src/locales/zh-TW/docs.json` | `75c1304a69e985b8478ed0dcbb00b1fb5bca8542ad54fc2478cf02584a897a66` |
| `ui/src/generated/docs.bundle.json` | `ccc80a3b8f8e21ae5f46656ac5ade883c1bd07053d043c1aa845043cac23e4fb` |
| `ui/src/features/docs/docs.css` | `f7a2b9d366a5b9fdd4ab2d6608eb41688e7626e7ca88373ae2cb9abaad0d2422` |
| `ui/src/features/docs/DocsShell.tsx` | `f5bdbd9e4923770104c542d39b29535ae8031418ec292e7fb3d59384f30e61d0` |
| `ui/src/features/docs/headingIds.ts` | `cde012e211330189ad50120131e15774644355d5b4fc9b0c8442b0322569bd6a` |
| `ui/src/features/docs/MermaidDiagram.tsx` | `eb25bfa0c5a03640903e6f323f006b5b047a14aab23545ca8696fe9d5bf8c086` |
| `ui/src/features/docs/reading.css` | `5f38c545b450e639c9c2671b6f3ed32b297f64b02be35af6a81b3c00918c3987` |
| `ui/src/features/docs/readingContext.ts` | `a0167ccbd9c007ae97fd8313efb474ee40ae3b65935b77d735107fb06a2a4646` |
| `ui/src/features/docs/ReadingOverview.tsx` | `20f7e359e73938ddbbc5dd9b8728c3724ca9dae1036d4263ca5a5eb595cd3b4e` |
| `ui/src/features/docs/types.ts` | `3378f865558f46fde311baacb68d03814a3c4b8787c215f758aa0d5ff4155133` |
| `ui/src/features/docs/useReadingChoice.ts` | `84ef88d1af7e7071e9929f1f5f439d3a49fe2559d1662ed02fc6895d65552431` |
| `ui/src/features/docs/components/AnimatedLoop.tsx` | `dd67c186cc2deb1d13b728a24031ad740ca35e6e7b58b10a9be2493e6293c7e8` |
| `ui/src/features/docs/components/ArchitectureGraph.tsx` | `88ca3a83a30583b97b5e42cc2254d46e1eb876309faddc052dc379151ab21189` |
| `ui/src/features/docs/components/StatusBadge.tsx` | `f3f516aa13177f711546140452c88a6f11e5533d35b8deb8246d06413b9cd892` |
| `ui/src/features/docs/views/ArchitectureView.tsx` | `3a331e7cca855ede30b4161fdd881d61a708b790d8c35e02db02d783ae267875` |
| `ui/src/features/docs/views/DecisionsView.tsx` | `665ccea68f5aeadf19e0fb301f5da7bd577b82f8868a2b6d0ddf926f14de450d` |
| `ui/src/features/docs/views/DevelopmentView.tsx` | `fe65a545e09019be44e83701f96ea027054536723d44828285a0135872dd4f8d` |
| `ui/src/features/docs/views/HandbookView.tsx` | `96fac0d69bfc5bd0bdd293b90332113846fa5a0db9f0243031058ac94c36a271` |
| `ui/src/features/docs/views/LearningView.tsx` | `d41e84fb0be447698b2733212cf02a54f023f9458a7ffa415ff1c3132ea3ac93` |
| `ui/src/features/docs/views/OverviewView.tsx` | `0eef3e39546a4b68be6cf87d1d2a188f9f421c8d99a2fec9b382346412899bc7` |
| `ui/src/features/docs/views/PackagesView.tsx` | `a02d23f04835528779b66b4c5225c3e33323c4ac9fcdaecef8ad6f2e65943ed9` |
| `ui/src/features/docs/views/SpecView.tsx` | `5c57555d8935196edeb852f4cfdb61b4fc2025b8b1acba1a41d8cae7218bbce6` |
| `ui/src/features/docs/views/StateView.tsx` | `7cc24fac5cb747f502b6bc2ffd32dcd64936ba804e64902602e9d6041f54d647` |
