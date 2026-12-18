> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# Route frame design adherence

Independent documentation recheck, 2026-10-13. **The cascade repair keeps the existing Home/006 frame.** It fixes the navigation regression a user reported and the language-control follow-up. It adds no new visual world or capability, and it grants no Owner Product PASS, Chief Architect FINAL PASS or Done. The status stays Review.

## Authority and exact repair

AGENTS.md, the existing Docs/Settings surface briefs and Home/006 still govern the design, and SPEC governs behavior. Because this is a bug fix in an existing world, the documenter created no root PRODUCT.md/DESIGN.md and no token sidecar. The documenter compared the five current files with `ui/node_modules/.cache/route-frame-baseline/`, including its saved `homeUx.css`, and read both final result JSONs, the original finish review and the completed verdict. This report is the only file the documenter wrote.

After a user went from Home to Knowledge, Docs and Settings, the desktop rail shrank from 72px to 56px, links from 56×58px to 34×34px and the topbar from 64px to 52px. The compressed styling stayed on the way back to Home. The cause was a lazy route that imported the base Home CSS again, after its refinement. Earlier checks opened each page directly and missed this SPA cascade sequence. That those checks passed does not cancel the regression the user saw.

| Exact source change | Design implication |
|---|---|
| `index.css` adds global `homeUx.css` after its existing global `home.css` import | One shared import point loads the base, then the refinement, before any lazy route. No base property value changes. |
| `SaiHome.tsx` removes its direct `homeUx.css` import | Home uses the global frame instead of loading its own refinement. |
| `SphereNetworkView.tsx` removes direct `home.css` and `homeUx.css` imports | Opening Knowledge can no longer append base or refinement sheets late and reorder the shared frame. |
| `SaiSurfaceShell.tsx` removes direct `home.css` and `homeUx.css` imports | Docs and Settings use the same global frame as Home and Knowledge. |
| `homeUx.css` prefixes exactly three existing header-language selectors and the existing mobile language-button selector with `.sai-home` | The higher specificity keeps the existing borderless, transparent header group and violet active state when later generic `.sai-lang` rules load. No declaration changes. The language control inside the Settings content is outside this header override. |

The four import diffs change no TypeScript behavior and no document or setting request. The homeUx diff changes selectors only and keeps every value, the mobile refinement included. A source search finds Home stylesheet imports only in `index.css`. The repair moves stylesheet imports and scopes specificity. It does not build a new frame, brand system or set of dimensions.

## Preservation recheck

An independent comparison with the sprint's frozen baseline finds **48/48 protected inventoried source files unchanged** across the canonical authority, content and Handbook paths, backend and config, and the API library. The comparison leaves out CURRENT_STATE and the append-only LOG execution tracking on purpose; it does not claim their bytes match. Within that inventory, SPEC, the original document authority and the transport seams are unchanged. The inventory does not cover untracked files or live Owner data.

The documenter also rechecked the earlier adherence fingerprints. Every inspected Docs source, component and locale hash is unchanged. Of the 31 earlier 007 fingerprints, only the intended shared shell, homeUx and index changes and the generated execution-tracking bundle differ. Every Settings component, premium style, copy, focus, masking, status-helper and API hash from the 008 inspection is unchanged. Of that report's 19 fingerprints, only the intended shared shell and homeUx differ. So the reading context, the permission, key and model request branches, credential masking and feedback logic keep the inspected bytes. The recheck did not rerun their behavior test suites.

## Final evidence and bounded disposition

`evidence/route-frame-final-dev/result.json` and `evidence/route-frame-final-production/result.json` **both PASS**. Each covers six contexts (1790/1440/390 widths × zh-TW/en) and **30 actual link-click navigation steps per environment**. Within each SPA session the capture script clicks from Home to Knowledge, Docs, Settings and back to Home, instead of opening each route on its own. Every desktop step keeps the 72px rail, 56×58px links and 64px topbar. Every mobile step keeps the 390×66px dock, 64×54px links and 60px topbar. Ground and brand-font metrics stay the same within each sequence.

In each environment, all six end-frame language measurements report border and padding 0px, active background `rgb(36,35,53)` and text `rgb(195,184,255)`. The documenter read these browser measurements from the results and did not rerun them. The script measures the language control at the final Home step only, not at each intermediate step.

The documenter looked at one image, the final built `1440-en-4.png`. In it, Settings keeps the roomy rail and the borderless violet header control, and the separate language control inside the content keeps its own style. `route-frame-finish-review.md` recorded the original finding. The completed `route-frame-fix-verdict.md` gives **disposition ship** and resolves that language cascade issue. Its reviewer opened the full built sequences at 1790px zh-TW and 390px en and attributed the final six-context metrics. This report supports that verdict. It gives no new whole-page score and does not claim the pages have no other defects.

API responses are labeled **MOCK**. The evidence does not exercise the Owner Runtime, a real provider call or real credentials or data. Mobile is viewport emulation. The frame captures ran with reduced motion on. This evidence does not cover normal-motion timing, WebGL scene readiness, a physical handset, screen readers or a full contrast and accessibility check. The documenter did not rerun browsers, the build, the detector or canonical validation, and made no UI, canonical, Git or Notion change. The parent executor owns engineering logging, canonical tracking and final delivery.

## Current source fingerprints

These SHA-256 hashes record what this inspection saw: the five repair files and a sample of the protected authority and behavior files. A later change to any of them needs a new inspection.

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
