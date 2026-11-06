> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-12-sai-ux\`

# Sai Core + Contextual HUD — initial published revision

Owner accepted the current UI and explicitly authorized an initial commit/push on 2026-10-13. This revision covers SAI-UX-001 → 002 → 003 only. Independent Chief Architect review remains pending; the tickets remain Review, not Done or FINAL PASS.

The existing Home now has a calm single Core, full-width writing area, readable conversation modes and a factual HUD: default summary → DOM timeline → optional existing desktop 3D. Actual Runtime Events/job metadata determine labels; unknown information is not converted to zero or success. No backend, trust/governance, data-reset or provider-policy change.

This Git snapshot contains code, the sprint's canonical documentation changes, reports and selected evidence. The full local gallery and raw capture archive remain at docs/reports/2026-10-12-sai-ux in the Owner's workspace and were not bulk-published. Local launchers, PID/startup dumps and duplicate raw videos are excluded. The generated docs bundle in this commit is built from the committed canonical sources, excluding unrelated Owner reset-preparation changes.

## Reports and validation

- [001 Executor Report](001-executor-report.md) and [selected design contract](design-contract.md). Static A/B comparison（已封存：reports-evidence-archive/2026-10-12-sai-ux/design-comparison.html） uses the same existing Core screenshot and clearly labelled illustrative scenes.
- [002 Executor Report](002-executor-report.md).
- [003 Executor Report](003-executor-report.md) and [technical source report](003-technical-source-report.md).
- 003 browser results（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/003-browser-evidence-summary.json）: 518 grouped checks passed; actual Groq run's10 event IDs match durable Runtime records.
- Final failure-seam regression（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/ux-publish-error-seam/error-seam-results.json）: 9 desktop/mobile checks passed. A terminal failure arriving before HTTP settlement remains failure, not Understanding or Sending; Core Canvas identity stays intact.
- 162 HUD source assertions and 25 presence/phase cases passed; TypeScript and production build passed. Existing unrelated lint/large-chunk warnings are retained.
- Mobile verification is browser emulation/synthesized touch. Screen-reader audio and physical handset tests are not claimed. Runtime lifecycle/failover fixtures are labelled MOCK; three actual synthetic Groq calls were used, no Qwen call.

## Before and after

![Desktop before/after — labelled baseline and actual idle](evidence/gallery-desktop-before-after.png)

![Mobile before/after — labelled baseline and actual idle](evidence/gallery-mobile-before-after.png)

## HUD

Desktop zh-TW, actual saved Groq run:

![Default factual HUD](evidence/ux003-live/desktop-zh-TW-hud-default.png)

Readable expanded timeline（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/ux003-live/desktop-zh-TW-hud-expanded.png）

Mobile English, the same actual saved run:

Mobile default HUD（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/ux003-live/mobile-en-hud-default.png）

Mobile expanded HUD（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/ux003-live/mobile-en-hud-expanded.png）

The archived ux003-live folder also contains bilingual desktop/mobile model-attempt details, recorded replay and optional desktop diagnostics with their JSON provenance. The ux002-final idle images provide the new input area in both languages and viewports. Before screenshots and the A/B Core reference remain labelled baseline/static evidence.

## Verified recordings

- 002 actual two-turn interaction, 30.16s（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/002-live-interaction.webm）
- 003 actual interaction, 20.76s（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/003-live-interaction.webm）
- 003 saved-run HUD disclosure/replay, 6.96s（已封存：reports-evidence-archive/2026-10-12-sai-ux/evidence/003-hud-review-interaction.webm）

These are the three named verified clips. Other raw recordings remain local. All model prompts were synthetic acceptance text. No real-data reset, Owner :8787 operation, new integration or later UX ticket was performed.
