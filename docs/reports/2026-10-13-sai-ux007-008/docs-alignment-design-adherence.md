> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# Docs alignment design adherence

Independent documenter recheck, 2026-10-13. **The two-file cleanup follows the existing Docs/Home/006 design direction.** It removes duplicate navigation context and an unintended nested inset. This is a requested presentation bug fix, not a new capability, status redesign or visual world. Review remains; this document grants no Owner Product PASS, Chief Architect FINAL PASS or Done.

## Exact source boundary

The documenter compared `DocsShell.tsx` and `reading.css` against the saved bytes in `ui/node_modules/.cache/docs-alignment-baseline/`. The complete diffs contain only:

- Removal of the conditional context row containing Back to reading guide and current route/source text, plus its now-unused ArrowLeft import and two row CSS rules. The three existing top tabs and source disclosure remain. Browser Back and primary Understand Sai tab provide the retained return paths.
- Addition of `padding:0` to scoped `.docs-reading .docs-view`. This overrides inherited `docs.css` padding of `30px 28px 72px` on desktop and `22px 16px 56px` on mobile. Existing outer reading padding supplies the consistent page gutter; Architecture/How it works and Progress no longer gain a second inset relative to the landing page.

The user's ambiguous "pendding" is treated as the visible padding/alignment issue identified by the executor from screenshots. No status named pending/planned/partial or source status is removed. This interpretation does not authorize rewriting architecture data. `ArchitectureView`, `ArchitectureGraph`, original document bodies, source-mode rendering, deep links, implementation-versus-SPEC mode and reading-state utilities are unchanged by these two diffs. The raw-source section retains its own file heading and parsed-source explanation after the duplicate row is removed.

The outer Home frame, tokens, type, tabs, source menu, mobile dock and recorded-snapshot/footer grammar remain incumbent. No global DESIGN.md, identity sidecar, API, governance contract or SPEC change is introduced. This documenter writes only this new adherence report; the parent owns canonical execution tracking and validation.

## Evidence and limits

The documenter read `evidence/docs-alignment/result.json`: **44/44 checks PASS**, 11 in each 1191px/390px × zh-TW/en context. The Edge gate runs with API MOCK, mobile viewport emulation and reduced motion. It checks equal landing/Architecture/Progress left edges, removed nested padding/context row, retained tabs, graph/source modes, SPEC and recorded implementation modes, keyboard top-tab navigation, Browser Back and no page horizontal overflow. These are supplied scripted checks, not this documenter's independent browser rerun or user research.

The documenter looked at `1191-en-architecture.png` and `390-zh-TW-architecture.png`: top navigation, heading and graph share the page gutter; duplicate back/context row is absent; SPEC/CURRENT_STATE controls and recorded-state disclosure remain visible. This is an explicit two-image sample, not a claim to inspect all user images or all four final captures. Mobile graph content is still pannable/cropped within its inherited graph viewport; this narrow alignment fix does not certify or redesign that graph behavior. The inherited English technical footer/export prose likewise remains outside this cleanup.

At the final documentation recheck, the documenter read the completed `evidence/docs-alignment-regression/qa-results.json`: **178/178 PASS**, zero failed checks. It read `docs-alignment-finish-review.md`: **SHIP at the requested alignment and redundant navigation-row scope**, after independent inspection of all four final PNGs, two user images and exact two-file diff. Its broader-replay qualification describes the review's earlier timing; the completed replay result is recorded here separately. It recomputed all ten source fingerprints: **10/10 unchanged** since this documenter's inspection.

Neither the targeted gate, broader replay nor scoped ship verdict establishes a new whole-page score. The earlier 007 score is historical full-review evidence, not a new score for this change. The executor supplied TypeScript/build PASS (1.95s), scoped lint clean and one detector result `[]`; those commands were not rerun by this documenter. The reviewer keeps the inherited dim graph nodes, partial mobile graph framing and technical copy as visible limitations outside the fix; no Architecture redesign or status-data removal is claimed.

No Owner Runtime, real provider/credential request or personal-data behavior is established. Physical handset, comprehensive assistive-technology/contrast coverage and normal-motion timing remain unverified by these captures. This documentation pass performs no UI/canonical/Git/Notion mutation.

## Current source fingerprints

SHA-256 values freeze inspected source and representative retained behavior/authority bytes. A later change to any of these files needs a fresh inspection.

| Source | SHA-256 |
|---|---|
| `ui/src/features/docs/DocsShell.tsx` | `025525bc196bf38afe1ea041d58615ae2bdbd210525e82b70ee35341cc189c1d` |
| `ui/src/features/docs/reading.css` | `5943f618221e4e4606a18d14aec5edb857ab9b9e90b18699484be3dc08c81c26` |
| `ui/src/features/docs/views/ArchitectureView.tsx` | `3a331e7cca855ede30b4161fdd881d61a708b790d8c35e02db02d783ae267875` |
| `ui/src/features/docs/views/DevelopmentView.tsx` | `fe65a545e09019be44e83701f96ea027054536723d44828285a0135872dd4f8d` |
| `ui/src/features/docs/components/ArchitectureGraph.tsx` | `88ca3a83a30583b97b5e42cc2254d46e1eb876309faddc052dc379151ab21189` |
| `ui/src/features/docs/readingContext.ts` | `a0167ccbd9c007ae97fd8313efb474ee40ae3b65935b77d735107fb06a2a4646` |
| `ui/src/features/docs/docs.css` | `f7a2b9d366a5b9fdd4ab2d6608eb41688e7626e7ca88373ae2cb9abaad0d2422` |
| `ui/src/components/SaiSurfaceShell.tsx` | `7807791ac306e8afd9e1b189ac736db006e4c77d1148e2431044929f7a323c44` |
| `ui/src/index.css` | `d8f0dbc716b41af2c31b883e3082681322593178169abe1dd918e41bcb412c9f` |
| `docs/source/SPEC.yaml` | `3571481d6815c8a4165413388c65113df7088b65a785116c4061cf431312a811` |
