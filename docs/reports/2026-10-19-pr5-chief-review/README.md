> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-19-pr5-chief-review\`

# Chief Architect review and browser smoke: PR #5

Review baseline: `739c86b38c74e85cc4f7b5424a108f6119cdefb4`.
Code follow-up: `2977b17e2519002ec2c8dc568cf9371cee78b221`.

## Scope and findings

The follow-up review checked the original two P1 fixes, the additional thematic-break quadratic fix, reset/restore lock ordering and reload behavior, human-confirmation boundaries, HTTP Host/framing integration, source aliases staying outside evidence, and the UI citation rendering boundary. The earlier REQUEST CHANGES was attached to `37286d8`; it is retained as history.

The original P1 findings are closed: Personal Context's append/index transaction shares reset/restore's reentrant write lock; Python and TypeScript carry the real column state; thematic suffix tables avoid rescanning the remaining line per marker. Regression coverage includes HTTP/store races, reload/reopen persistence, counted scan work, pathological numeric/bullet/mixed-marker inputs, and table/regex equivalence.

One additional concurrent key-save defect was reproduced during this review: two saves could overwrite the shared `.env.local.tmp`, lose a sibling update, or fail when the other request replaced the temporary file. `2977b17` serializes the complete read/modify/replace and process-env transaction, creates unique restrictive temporary files, and cleans failed attempts. New tests cover concurrent saves and failed-replace rollback; only synthetic values were used. This is process-local serialization for the threaded runtime, not a claim of cross-process file transactions.

## Verification

- Original `739c86b` full suite rerun: **2294 passed, 1 skipped in 627.89 s**.
- Updated-code full suite: **2296 passed, 1 skipped in 598.42s**.
- Affected key-save / Track A tests: **51 passed in 18.54 s**.
- Nine UI checks: **9/9 PASS**.
- TypeScript app + node configurations: **PASS**.
- UI production build: **PASS**; existing chunk-size advisory remains non-blocking.
- Canonical documentation validation: **PASS**.

## Browser smoke: PASS

The smoke test used the Sai UI on localhost:5173 and the real HTTP runtime on localhost:8895 with an isolated scratch SAI_ROOT and SAI_REQUIRE_ISOLATED_ROOT=1. Synthetic assistant text passed through the production Python citation finalizer, persisted in the normal conversation store, loaded through the real conversation APIs, and rendered by the production MarkdownMessage/CitationMark components. No live provider calls, real keys, owner data, or deployment were used.

Confirmed source A/B previews resolve to the correct title/snippet and exact HTTPS URL; external links retain target=_blank and noopener/noreferrer/nofollow; inline, fenced and quoted code keep array indexes and literal SOURCE syntax; prose-only leaks and fabricated bare citations are removed; Enter opens the preview, focus enters its dialog, Tab reaches the source link, and Escape restores focus to the originating mark. Reload restores the conversation/catalog through the normal API. Desktop and 390x844 tests passed; mobile source-B preview stayed within left=108/right=381 and there was no document-level horizontal overflow. Screenshots and DOM measurements accompany this report.

A separate temporary browser harness imported the exact production TS scanner and ran 500/1000/2000 markers, 200 KB numeric/bullet/mixed prefixes, and 1 MB inline code. All seven cases passed. Best scan+inject times for 200 KB were **19.3 / 24.2 / 27.4 ms**; 1 MB/250k inline spans took **259.7 ms**. These are smoke timings, not a benchmark. The test UI remained responsive after completion. Browser console had **zero errors** and the existing THREE.Clock deprecation warning.

UI/scanner module bytes are unchanged by `2977b17`; its extra change is the backend key-save transaction, covered by the updated-code tests.

## Evidence

- [Desktop source preview](citation-desktop.png)
- [Mobile source preview](citation-mobile.png)
- Browser scanner results（已封存：reports-evidence-archive/2026-10-19-pr5-chief-review/browser-scanner-results.json）
- [Browser screenshot](scanner-browser.png)
- Browser flow and isolation record（已封存：reports-evidence-archive/2026-10-19-pr5-chief-review/browser-smoke-evidence.json）
- Desktop DOM / mobile DOM（已封存：reports-evidence-archive/2026-10-19-pr5-chief-review/desktop-dom.json、reports-evidence-archive/2026-10-19-pr5-chief-review/mobile-dom.json）
- UI check outputs（已封存：reports-evidence-archive/2026-10-19-pr5-chief-review/ui-checks.json）

## Review status

**PASS / no open merge-blocking findings found within the reviewed scope.** The owner may merge after the latest GitHub checks are green. This is a Chief Architect review opinion, published as an ordinary PR comment because the connected account is the PR author; it is not a formal GitHub APPROVE Review. No merge performed. Subsequent evidence-only commit changes documentation and screenshots; production code and test bytes remain those verified at `2977b17`.
