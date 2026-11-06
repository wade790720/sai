> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# SAI-RELEASE-001-FIX-001 — Independent Engineering and Security Review

Engineering **PASS**; Security **PASS WITH LIMITATIONS** for the UI-only release. No blocking source finding. This is not the Chief Architect final release approval.

Reviewed published main 52f45eaafa20f6d20be1023e279a02242436477c against candidate HEAD 0a4144187529a7c2d1ad577641a3bea68d220f2b plus the three Docs repair files and RuntimeControl recovery correction. Exact full tracked main-to-candidate diff plus the new helper and all changed UI source SHA-256 values are preserved in this report folder. Zero diff in backend, config, SPEC, ADR, existing API and Vite lifecycle guard.

## Independent verification

- Release settings/provider/i18n suite: **110/110 PASS**; additional foreign-Origin deny and legitimate-Origin allow tests: **2/2 PASS**. Total **112 passed** (final rerun recorded in engineering-security-tests.txt), sandbox guards active, scratch roots only, no Owner port/runtime or provider calls. XML names every test.
- Resolver source audit and independent execution: **12/12 cases PASS**, plus **24/24 existing Markdown links resolve**. Metadata IDs are retained, sibling/parent/hash/query links route to the handbook; missing metadata, malformed escapes, root traversal, encoded absolute paths and NUL are refused. ReactMarkdown default URL sanitization remains active.
- Reading context source audit: hash is decoded safely in restore before the new focus branch can run; heading target receives tabindex=-1 and focus without disrupting restored scroll. No API/storage contract change.

## Supplemental HTTP security materiality

Clean published main was archived to ignored scratch storage and tested from its own working directory with its existing conftest isolation guards. Result: **12 passed, 7 failed in 14.95s** (18 HTTP input cases plus foreign-Origin denial). It reproduces the release failure set exactly: five malformed Content-Length variants and the truncated-body case return explicit AdGuard blocking pages; the one-byte-over-limit actual body returns status 0. The last cause is unresolved: the response-reader converts timeout/reset/closed-without-response to empty bytes, so no payload proves AdGuard caused it.

These failures do not establish a UI release regression: input limiter, response handler, tests and Origin boundary are unchanged from main. Source rejects declared length above the limit before reading; huge declared-body and bounded-read tests pass. No security control was disabled, bypassed, or changed. Malformed-HTTP assurance remains **LIMITED**, not global Security PASS. Preserve main-security-baseline.txt/XML and the original release SEC evidence. Native browser/runtime assurance remains the separate native reviewer gate and is not substituted for failed cases.

## Worktree inventory and cleanup assessment

inventory-review.json publishes counts/categories only, with no private filenames or contents. Owner tracked/untracked changes must remain; private/runtime/test/context/Knowledge artifacts are not release cleanup targets. Clean Claude worktree remains active and must be retained. Owner approved UI duplication was 32/34 at snapshot because the Docs repair now differs; count is evidence, not permission to discard working files.

The proposed index-only restore from main can stage target tree entries without altering working bytes; switching main can then preserve remaining working changes. It must be prototyped and checked with before/after protected working-file hashes, all incoming HEAD-to-main paths including newly tracked files, staged-state audit and untracked collision refusal. Never broaden it to working-tree restore/reset/clean. Branch deletion requires ancestor-main and no-active-checkout proof after push. This reviewer performed no Git mutation or cleanup.

Report source hashes must still match at integration. Canonical release logging belongs to the orchestrating engineering session.

Final recovery correction source audit: RuntimeControl clears its stale startup/restart detail only after an awaited actual HTTP-successful runtimeStatus() response. Failed requests retain detail; no reachability is synthesized. Final relevant 112-case suite reran after this fourth-file change, and the source hashes/diff were refreshed.
