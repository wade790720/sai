> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# WORLD-UI-002 Executor Report

**Implementation internally verified; Review.** Chief Architect and Owner acceptance remain pending. No Done / FINAL PASS claim. This stage passed its engineering/browser gate before SAI-UX-005 starts.

## Result and comparison

Selecting a Knowledge node now exposes its identity and Inspector ahead of the object list. Desktop opens bounded details in the existing rail; mobile presents a sticky selection strip and explicit inspection control. Deep-list selection reveals that strip without stealing keyboard focus. Explicit Open focuses the details; Close/Escape preserves selection and returns focus. Long details scroll within their own bounded region, and the original 3D canvas remains usable.

The small static example did not reproduce the long-scroll issue. Actual scratch Runtime records did: mobile Inspector top 4218px, list height 3997.5px, viewport height 844px. After the change, the selected strip was at 264.69px. Desktop's pre-existing list cap already kept the old Inspector visible; the change improves hierarchy and selected-state access there rather than claiming a desktop 4000px defect.

Runtime Concepts provide an exact-candidate-ID handoff to the original Personal World review panel. Closing that panel restores the original selection and Review control focus. Confirm, Reject, edit, Domain confirm/reject/rename and placement attach/detach retain their existing endpoints, stable IDs, revision guards and provenance. Runtime Domains expose recorded facts and retain their non-enterable, non-Galaxy semantics. Confirmation is described as human adoption, not verification.

The entire curated example dataset is now visibly labelled. Relevant original review controls, metadata, placement and history copy were translated for English; source content and stored names remain original data. Reset and Self flows were not changed or exercised.

## Design decision and code review

A native selected-object disclosure was chosen over a floating/modal drawer. It keeps context in the same rail, avoids Canvas overlays/focus traps, and is reversible presentation state with no extra dependency or store. The established graphite palette/type and restrained functional accent remain. New targets are at least 44px; focus is explicit; no new animated selection effect is needed.

Source inspection confirmed the shared usePersonalUniverse hook and mergeRuntime projection remain unchanged. Concept depth still unmounts 3D Canvas. Governance handlers, payload construction and expected revisions remain unchanged. Seven UI files carry the presentation change: App, Inspector, SceneObjectNav, existing CSS, PersonalUniversePanel and the two Knowledge locale files. One regression test was repaired to write export output to pytest's temporary directory.

## Verification

- TypeScript plus Vite production build: exit 0, final ready3 build in 1.35s. Knowledge export prehook skipped.
- Full UI lint: exit 0, existing warnings retained. Changed-source checks: 0 errors; 208 en/zh-TW locale leaves match. Diff whitespace check passed.
- Frontend checks: knowledge-merge, circuit-geometry, review-ux and world-explain all passed.
- Backend Knowledge governance/trust, World and CLAIM-candidate regression: 127 passed. Initial 124/3 sandbox socket failures were retained; scoped loopback rerun kept pytest isolation.
- Knowledge hierarchy/layout/usability/i18n regression: 38 passed. Export-test isolation fix: 6 layout/export tests passed and original generated Knowledge bytes retained.
- Real Edge Chromium: desktop 1440×1000/mobile 390×844, zh-TW/en, reduced/default motion, touch taps, empty/selected/long/deep-list, hierarchy enter/back, explicit keyboard focus/Escape/return, source labels, original Candidate review, Domain controls and placement. 132 main + 56 final checks passed; 28 successful actual scratch governance mutations. No page exceptions, horizontal overflow, Owner 8787 or model-provider calls in the final gate.
- Preservation: 299 checks passed across prior files, exact old log prefixes and unrelated canonical fields. Canonical docs validation/bundle follows the verified stage record.

## Failures, repairs and evidence limits

The mobile review focus initially depended on a parent single requestAnimationFrame; child mounting could happen later, leaving focus unassigned. An exact-ID mounted-readiness callback now focuses the actual Close control. All four desktop/mobile/language contexts passed the focused recheck.

The first harness misclassified 72 blocked Google Fonts/AdGuard resource requests as Owner/model calls, despite 132 UI assertions and 24 mutations passing. Raw failure JSON was preserved; classification was corrected. Later false failures were traced to a `.last()` selector racing Domain projection and regexes matching Chinese fixture names; stable IDs and actual control selectors fixed the harness. The real mobile focus failure was retained and repaired separately. Final 56/56 passed.

The legacy export regression indirectly rewrote only generated_at in the working bundle. Both observed versions were retained, original bytes restored, and the test redirected to temp output with an explicit working-file preservation assertion. No Knowledge content was changed. Initial sandbox browser/socket failures are recorded in qa-setup-record.json. In-app browser navigation also timed out; actual development-browser tests and screenshots were obtained through the authorized Edge harness.

QA blocked external fonts/extension resources, so captures use installed fallback font resolution. Mobile verification is viewport/touch emulation, not a physical handset; Safari browser chrome, safe areas and software keyboard remain Owner-device checks.

## Evidence and handoff

Before: evidence/002-before/ and 002-before-dense/. After: 002-after/; final copy/focus/default/reduced screenshots: 002-final/. Actual interaction videos and 5s review clips are retained. JSON records include actual 8792 requests/responses, fixture IDs, status/provenance and projection snapshots; screenshots are original browser output.

Runtime uses a guarded scratch SAI_ROOT, workspace.sai-ux-round2-mock and MOCK provider only on 8792; Growth/World automation/Read-Now/search are off. No personal data copied, provider key loaded, paid call, reset, Galaxy promotion, Source Trust/Knowledge contract change, merge, commit or push. Original Notion Parent Task is retained. Continue only to SAI-UX-005 under current authorization; independent product/architecture acceptance remains pending.
# Final scoped visual follow-up: 2026-10-13

After the original WORLD-UI-002 gate/report, an internal Impeccable finish review found two craft issues: the selected record used an eyebrow above its title, and its action icons used Unicode glyphs. The record type now appears as a localized factual row inside details; actions use Lucide chevrons/arrows. Accessible labels and original focus/governance behavior remain intact. The new locale leaf is included in both languages.

`evidence/002-visual-final/qa-results.json`: 56/56 assertions PASS across desktop/mobile, en/zh-TW, normal/reduced motion; no writes or Owner/provider requests. Actual fresh captures replace earlier captures as the final appearance proof. TypeScript/Vite final build passed in `005-build-visual-final.txt`; final scoped lint is clean. `005-finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-finish-review.md） preserves the original findings and two-fix-only ship verdict; it does not certify Chief Architect/Owner acceptance. This supplement is included in the SAI-UX-005 engineering log and appended to Notion with fresh native screenshots. WORLD-UI-002 remains Review.

