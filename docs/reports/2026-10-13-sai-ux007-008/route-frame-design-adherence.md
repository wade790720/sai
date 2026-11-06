> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# Route frame design adherence

Independent documentation recheck, 2026-10-13. **The scoped cascade repair preserves the incumbent Home/006 frame.** This addresses the user-reported navigation regression and its bounded language-control follow-up. It creates no new visual world or capability and grants no Owner Product PASS, Chief Architect FINAL PASS or Done. Keep Review.

## Authority and exact repair

AGENTS.md, the existing Docs/Settings surface briefs and Home/006 remain the applicable authority; SPEC remains authoritative for behavior. The document workflow is adapted to the existing-world bug fix: no root PRODUCT.md/DESIGN.md or token sidecar is created. Inspected the exact current five files against `ui/node_modules/.cache/route-frame-baseline/`, including its saved `homeUx.css`; read both final result JSONs, the original fresh finish review and completed bounded verdict. This documenter writes only this new report.

The original symptom was a desktop rail shrinking from 72px to 56px, links from 56×58px to 34×34px and topbar from 64px to 52px after Home → Knowledge → Docs → Settings, with compressed styling persisting on return Home. A lazy route reimported base Home CSS after its refinement. Earlier direct-page checks missed that SPA cascade sequence; their previous completeness should not be used to dismiss the user's observed regression.

| Exact source change | Design implication |
|---|---|
| `index.css` adds global `homeUx.css` after its existing global `home.css` import | One shared ownership point orders base then refinement before lazy destinations. No base property values change. |
| `SaiHome.tsx` removes its direct `homeUx.css` import | Home consumes the globally established frame instead of loading a route-owned refinement. |
| `SphereNetworkView.tsx` removes direct `home.css` and `homeUx.css` imports | Entering Knowledge cannot append late base/refinement sheets and reorder the shared frame. |
| `SaiSurfaceShell.tsx` removes direct `home.css` and `homeUx.css` imports | Docs and Settings consume the same globally ordered frame as Home and Knowledge. |
| `homeUx.css` prefixes exactly three existing header-language selectors and the existing mobile language-button selector with `.sai-home` | Specificity preserves incumbent borderless/transparent header group and violet active treatment against later generic `.sai-lang` rules. All declarations remain unchanged; Settings' in-content language control stays outside this header override. |

The four import diffs contain no TypeScript behavior or document/setting request changes. The homeUx diff changes selectors only, retaining existing values, including the mobile refinement. A source search finds the only Home stylesheet imports in `index.css`. This is stylesheet ownership and scoped specificity repair, not a new frame implementation, brand system or dimension redesign.

## Preservation recheck

Independent comparison with the sprint's frozen baseline finds **48/48 protected inventoried source files unchanged** across canonical authority/content/Handbook, backend/config and API-library paths, excluding CURRENT_STATE and append-only LOG execution tracking. Those exclusions are explicit, not claims of canonical metadata byte identity. SPEC, original document authority and transport seams are therefore retained within that inventory; it does not cover arbitrary untracked files or live Owner data.

Rechecked earlier adherence fingerprints: all inspected Docs source/component/locale hashes remain unchanged; among the 31 earlier 007 fingerprints only intended shared shell/homeUx/index ownership changes and generated execution-tracking bundle differ. All Settings component, premium style, copy, focus, masking, status-helper and API hashes from the 008 inspection remain unchanged; among that report's 19 fingerprints only intended shared shell and homeUx differ. Thus the existing reading context, permission/key/model request branches, credential masking and feedback logic retain the inspected bytes. This recheck does not claim to repeat their full behavior test suites.

## Final evidence and bounded disposition

Read `evidence/route-frame-final-dev/result.json` and `evidence/route-frame-final-production/result.json`: **both PASS**, six contexts each (1790/1440/390 widths × zh-TW/en), **30 actual link-click navigation steps per environment**. The capture script traverses Home → Knowledge → Docs → Settings → Home within each SPA session, rather than independently opening each route. Every desktop step retains 72px rail, 56×58px link and 64px topbar; every mobile step retains 390×66px dock, 64×54px link and 60px topbar. Ground and brand-font metrics remain stable within each sequence.

All six end-frame language measurements per environment report border/padding 0px, active background `rgb(36,35,53)` and text `rgb(195,184,255)`. These are supplied browser measurements read from the results, not measurements rerun by this documenter. The script measures language at the final Home step; it does not record computed language values independently at every intermediate step.

This documenter visually inspected final built `1440-en-4.png`: Settings retains the roomy rail and borderless violet header control while its separate in-content language control retains its own treatment. This is one explicit image sample. `route-frame-finish-review.md` preserved the original fix finding; read completed `route-frame-fix-verdict.md`, **disposition ship**, resolving that named language cascade issue. The reviewer independently opened full built sequences at 1790px zh-TW and 390px en and attributed the final six-context metrics. This report supports that bounded verdict without asserting a new whole-page score or universal absence of defects.

API responses are explicitly **MOCK**; no Owner Runtime, real provider call or real credential/data flow is established. Mobile is viewport emulation. Reduced motion is enabled in the frame captures; normal-motion timing, WebGL scene readiness, physical handset behavior, screen-reader coverage and complete contrast/accessibility certification are outside this repair evidence. This documenter did not rerun browsers, build, detector or canonical validation, and performed no UI/canonical/Git/Notion operation. The parent executor owns engineering logging, canonical tracking and final delivery.

## Current source fingerprints

SHA-256 freezes this inspection, including the five intentional repair files and representative protected authority/behavior files. Later source changes require applicable reinspection.

| Source | SHA-256 |
|---|---|
| `ui/src/index.css` | `d8f0dbc716b41af2c31b883e3082681322593178169abe1dd918e41bcb412c9f` |
| `ui/src/features/home/SaiHome.tsx` | `a70535ff2fc7f7f2ca701560aa1f4920eec251b69830dedbf0fc267937043dc3` |
| `ui/src/features/knowledge-universe/SphereNetworkView.tsx` | `2ac116a42adccfb1692ce232a503f0e770cf6667043b65edfed682665aaeaf54` |
| `ui/src/components/SaiSurfaceShell.tsx` | `7807791ac306e8afd9e1b189ac736db006e4c77d1148e2431044929f7a323c44` |
| `ui/src/features/home/homeUx.css` | `b5f3ea12f5a3dc77a763e6e593b9a7ac816e14a47af7c8ad009e7cef7caa47b7` |
| `ui/src/features/home/home.css` | `2865ddf76520304ff7fe29fde476c2c4eda0ad2635ac7ca2399504b6bb6fd2b3` |
| `ui/src/lib/runtimeApi.ts` | `9972e96743329cdd88065fa9f06ba99b7568d17662cbc70a594d14591fdb948c` |
| `ui/src/lib/runtimeConnection.ts` | `cb8837816f620a6286a26330cbf93840729b0e0650f16e233b5a3e259bf11ff1` |
| `ui/src/features/settings/ProviderKeysPage.tsx` | `099884e28af57e7a7904479d8d25245eaa888e6fede5d45b9fe73ebf33f7adf0` |
| `ui/src/features/settings/ProviderControl.tsx` | `99783460812a42bff8a7668d79d6bd448d7ca6061e2d9b83b0331e4406b67bbe` |
| `ui/src/features/settings/useDialogFocus.ts` | `a95facb8182e2515e59d74c5e90ebf4278e740c7707d83497b5f9320f429b31d` |
| `ui/src/features/docs/readingContext.ts` | `a0167ccbd9c007ae97fd8313efb474ee40ae3b65935b77d735107fb06a2a4646` |
| `docs/source/SPEC.yaml` | `3571481d6815c8a4165413388c65113df7088b65a785116c4061cf431312a811` |
| `docs/source/DECISIONS.json` | `e2514a056bb090550eb28279af0cce4b4a4b1f9595164b636c9073716d90ff7c` |
