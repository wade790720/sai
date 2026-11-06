> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

disposition: fix

# Cross-route frame regression — fresh finish review

Scope: the user's reported rail/sidebar compression when navigating Home → Knowledge → Docs → Settings → Home, and the shared frame cascade affected by its repair. This is a fresh evidence review, not a new whole-page score, Owner acceptance, or FINAL PASS. No UI edits, recaptures, or second detector were performed by this reviewer.

## Authority and inspected evidence

Read AGENTS.md, canonical SPEC/state and recent LOG entries, the Docs and Settings surface briefs, the incumbent Home/006 review, Impeccable context/polish guidance and craft floor, the route-frame capture script, and the relevant source rules. Root PRODUCT.md/DESIGN.md remain absent; existing Home and pinned surface briefs supply visual authority for this scoped correction.

Opened both actual user screenshots: `codex-clipboard-d9343006-8acf-4d64-add5-967034529bb1.png` shows the roomy original Home rail; `codex-clipboard-7640b7f7-c8e4-449a-9d38-1b944c812911.png` shows the compressed Settings rail and topbar. Their evidence contradicts the completeness of the earlier route-local shipping verdicts for this frame path.

Opened all 30 `evidence/route-frame-fixed/*.png` captures: five actual SPA navigation steps in each of six contexts (1790/1440/390 widths × zh-TW/en). Also opened before Home/Settings desktop and mobile Settings samples, and production samples `1790-zh-TW-4.png`, `390-en-4.png`, and `1440-en-5.png`. Read all three result JSONs. The production evidence uses the same real link-click path; the supplied script does not replace it with repeated direct navigation. MOCK API fixtures are explicitly marked.

## Findings

**Resolved: route-triggered rail and topbar compression.** Before evidence records 72px desktop rail, 56×58px links, and 64px topbar becoming 56px, 34×34px, and 52px after lazy route loading, persisting on return Home. The mobile dock becomes only 48px wide. This matches the user's images and report. Every fixed and production step preserves desktop 72px/56×58px/64px, or mobile 390×66px dock/64×54px links/60px topbar. Visually the four destinations keep their navigation position, legibility and active indication; returning Home no longer retains the compressed frame. Shared ground and brand-size metrics also remain stable within each context.

The baseline-to-current four-file diff supports the narrow cause correction: global `index.css` now imports `home.css` then `homeUx.css` once; route/component imports of those sheets were removed. Those four diffs contain CSS ownership/import changes only, without changed style values or TypeScript behavior. This is an appropriate repair level for late stylesheet ordering.

**Remaining material fix: restore the incumbent header language control.** The original user Home and `route-frame-before/1790-zh-TW-1.png` show a borderless language group with a violet active button. The fixed Home captures show a bordered group with a teal active button; Docs/Settings show a bordered group with a gray/violet active button. Production samples retain this discrepancy. The frame now has stable geometry, but its header styling still changes by route and no longer preserves original Home.

Source explains it: `homeUx.css` lines 32–34 define the intended borderless, transparent group and violet active treatment. `LanguageSwitcher.css` defines `.sai-lang`, `.sai-lang button`, and `.sai-lang button.is-active` with equal specificity and is loaded later than the new global refinement. Its generic component border/background/button rules can therefore win. This is a cascade regression caused by the scoped repair, not a request to redesign the language widget.

Restore ownership at the narrow Home-shell selectors while retaining existing values and the existing mobile refinement. Cover container, button, active treatment and applicable header focus styling consistently; leave the Settings in-content language control outside this override. Then confirm borderless violet header treatment on Home → Knowledge → Docs → Settings → Home at representative desktop/mobile sizes in both locales, including the built UI. Preserve the resolved rail/dock dimensions. No wider design hunt or new score is needed.

## Evidence limits and disposition

The supplied `detector-route-frame.json` is `[]`; it does not override the rendered language-control discrepancy. TypeScript/build success is executor-supplied evidence, not a command run by this reviewer. Browser contexts use reduced motion; screenshots do not certify normal-motion timing or settled WebGL rendering. Some Knowledge/Home scene bodies are absent in captured frames; this review grants no scene-readiness conclusion. Mobile is browser viewport emulation, not physical-phone testing. API responses are MOCK and prove no live Runtime/provider/data behavior. This pass does not certify keyboard/screen-reader or all contrast states.

Disposition **fix** for one remaining shared-header cascade defect. The reported rail/dock compression itself is resolved in the reviewed dev and built evidence. Recapture is warranted only after the language-style correction, with a bounded verdict on that named fix.

---

## 附錄：原 `route-frame-fix-verdict.md`（2026-10-26 併入，內容原樣）

> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

disposition: ship

# Bounded verdict — shared-header language cascade

This verdict addresses only the remaining language-control finding in `route-frame-finish-review.md`. That original report is preserved. No new defect hunt, detector, browser run, UI edit, or whole-page scoring was performed. Ship means the reviewed frame correction is resolved; it does not confer Owner acceptance, FINAL PASS, or certification of all SAI-UX-007/008 behavior.

**Resolved.** The baseline-to-current `homeUx.css` diff adds `.sai-home` to exactly the three existing header language selectors and the existing mobile button selector. All declaration values are unchanged. This gives the incumbent shell treatment precedence over generic `.sai-lang` styling while retaining the mobile refinement and leaving Settings' in-content language control outside the override.

Opened the ten final built-UI screenshots comprising full Home → Knowledge → Docs → Settings → Home sequences at 1790px zh-TW and 390px en (`evidence/route-frame-final-production/1790-zh-TW-1.png` through `-5.png`, and `390-en-1.png` through `-5.png`). Every header has the intended borderless language group and violet active button, including return Home. Settings' in-content language group retains its own treatment. The header again matches the borderless violet treatment in the user's original Home image, rather than the bordered teal/gray intermediate repair. The roomy rail and full-width mobile dock remain intact throughout these sequences.

Read `route-frame-final-dev/result.json` and `route-frame-final-production/result.json`: both report PASS for all six contexts and 30 real-click steps, preserving desktop 72px rail / 56×58px links / 64px topbar and mobile 390×66px dock / 64×54px links / 60px topbar. Executor additionally supplies six-context end-frame computed language evidence: border 0, padding 0, active background `rgb(36, 35, 53)` and text `rgb(195, 184, 255)`; this is supplied evidence, not a measurement performed by this reviewer. The reported 1.54s successful post-fix build is likewise executor evidence.

No further material fix remains in the named language finding. The earlier rail/dock resolution survives this bounded confirmation. Evidence limits remain: API responses are explicitly MOCK, mobile is viewport emulation, reduced motion is enabled, and this pass does not establish live Runtime/provider behavior, scene readiness, normal-motion timing, physical-phone behavior, or comprehensive accessibility coverage.
