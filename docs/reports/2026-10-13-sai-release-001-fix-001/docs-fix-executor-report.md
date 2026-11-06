> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# SAI-RELEASE-001-FIX-001 — Docs link repair

Implemented the bounded UI repair for B-DOCS-001 in the approved release worktree only. The original Markdown remains verbatim. This executor verification does not claim Chief Architect FINALPASS or final release approval.

`handbookLinks.ts` resolves relative Markdown filenames against the active article's original `path`, normalizes dot/parent segments, rejects traversal beyond Handbook, then maps through existing page metadata to stable route IDs. It preserves query/hash suffixes. Same-page hashes use the active page's stable route. External/scheme/protocol-relative/absolute and non-Markdown targets remain unchanged. Missing metadata, declared missing pages, malformed encodings and escaping paths become honest disabled links, keyboard-reachable with the existing localized missing-document description.

`HandbookView.tsx` applies the resolver only in its Markdown anchor renderer. Valid internal targets use React Router Link with existing reading-focus state. `readingContext.ts` focuses a requested hash target after scroll restoration; ordinary document navigation still focuses the article heading. No canonical prose, page IDs, backend, authority boundary, bundle source, or graph UX was changed.

Verification:

- Pure resolver:20PASS, including metadata IDs deliberately different from filenames, query/hash preservation, external targets, negative boundaries, and all24original Handbook file/hash links.
- Actual Microsoft Edge:72PASS, four contexts (1440×844/390×844, en/zh-TW). Real original sibling, parent-directory and same-page hash links; keyboard Enter and target focus; Back/Forward, refresh; mixed file/hash; external target preservation; missing/escaping targets and unknown route honesty; overflow and page exceptions.
- Browser-only intercepted bundle includes a clearly labeled MOCK navigation appendix for absent negative/external/mixed cases. Original file/hash links are real bundle links. Runtime API responses are explicitly MOCK. No Owner data/runtime/provider was touched.
-16final successful screenshots and4WebMvideos in `evidence/docs-link-fix`; originalblocked reports retained separately. `results.json` is the final72PASS run. Old `*-failure.png` remain historical harness evidence, not current product failures.
- Scoped oxlint clean. TypeScript verification tracked separately with final completion output.

Harness failures were retained: first selector matched both prose and pagination; second checks raced React article replacement and used an unencoded Unicode href selector; next attempt used a copied5173fixture default. Narrowed prose selection, rendered article waits, encoding-independent hash selection and explicit5175origin resolved these test issues. Initial implementation helper was launched from ui with repo-relative paths and failed before source mutations; reapplied at repo root and removed only its empty helper directory. Initial scoped lint warning from a control-character regex was corrected to explicit string checks. These failures were not hidden or interpreted as app success.

Meaningful followup: independently review the three source files and rerun final release gates. Existing mobile architecture clipping remains the previously documented separate graph followup.

Final TypeScript: npx --no-install tsc -b completed exit0 after last source change. Machine evidence: docs-fix-executor-result.json; three final SHA256 hashes recorded. Original Handbook prose independently matches generated bundle bodies.
