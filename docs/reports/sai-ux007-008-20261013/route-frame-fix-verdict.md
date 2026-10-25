> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-ux007-008-20261013\`

disposition: ship

# Bounded verdict — shared-header language cascade

This verdict addresses only the remaining language-control finding in `route-frame-finish-review.md`. That original report is preserved. No new defect hunt, detector, browser run, UI edit, or whole-page scoring was performed. Ship means the reviewed frame correction is resolved; it does not confer Owner acceptance, FINAL PASS, or certification of all SAI-UX-007/008 behavior.

**Resolved.** The baseline-to-current `homeUx.css` diff adds `.sai-home` to exactly the three existing header language selectors and the existing mobile button selector. All declaration values are unchanged. This gives the incumbent shell treatment precedence over generic `.sai-lang` styling while retaining the mobile refinement and leaving Settings' in-content language control outside the override.

Opened the ten final built-UI screenshots comprising full Home → Knowledge → Docs → Settings → Home sequences at 1790px zh-TW and 390px en (`evidence/route-frame-final-production/1790-zh-TW-1.png` through `-5.png`, and `390-en-1.png` through `-5.png`). Every header has the intended borderless language group and violet active button, including return Home. Settings' in-content language group retains its own treatment. The header again matches the borderless violet treatment in the user's original Home image, rather than the bordered teal/gray intermediate repair. The roomy rail and full-width mobile dock remain intact throughout these sequences.

Read `route-frame-final-dev/result.json` and `route-frame-final-production/result.json`: both report PASS for all six contexts and 30 real-click steps, preserving desktop 72px rail / 56×58px links / 64px topbar and mobile 390×66px dock / 64×54px links / 60px topbar. Executor additionally supplies six-context end-frame computed language evidence: border 0, padding 0, active background `rgb(36, 35, 53)` and text `rgb(195, 184, 255)`; this is supplied evidence, not a measurement performed by this reviewer. The reported 1.54s successful post-fix build is likewise executor evidence.

No further material fix remains in the named language finding. The earlier rail/dock resolution survives this bounded confirmation. Evidence limits remain: API responses are explicitly MOCK, mobile is viewport emulation, reduced motion is enabled, and this pass does not establish live Runtime/provider behavior, scene readiness, normal-motion timing, physical-phone behavior, or comprehensive accessibility coverage.
