> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# SAI-RELEASE-001-FIX-001: Docs link repair

Repaired B-DOCS-001 in the UI, in the approved release worktree only. The original Markdown remains verbatim. This executor verification does not claim Chief Architect FINALPASS or final release approval.

`handbookLinks.ts` resolves relative Markdown filenames against the active article's original `path`, normalizes dot/parent segments, rejects traversal beyond Handbook, then maps through existing page metadata to stable route IDs. It preserves query/hash suffixes. Same-page hashes use the active page's stable route. External/scheme/protocol-relative/absolute and non-Markdown targets remain unchanged. Missing metadata, declared missing pages, malformed encodings and escaping paths become disabled links. They stay keyboard-reachable and carry the existing localized missing-document description.

`HandbookView.tsx` applies the resolver only in its Markdown anchor renderer. Valid internal targets use React Router Link with existing reading-focus state. `readingContext.ts` focuses a requested hash target after scroll restoration; ordinary document navigation still focuses the article heading. No canonical prose, page IDs, backend, authority boundary, bundle source, or graph UX was changed.

Verification:

- Pure resolver: 20 PASS, including metadata IDs deliberately different from filenames, query/hash preservation, external targets, negative boundaries, and all 24 original Handbook file/hash links.
- Microsoft Edge: 72 PASS in four contexts (1440×844/390×844, en/zh-TW). The run covers real original sibling, parent-directory and same-page hash links; keyboard Enter and target focus; Back/Forward, refresh; mixed file/hash; external target preservation; missing/escaping targets and unknown route honesty; overflow and page exceptions.
- The browser-only intercepted bundle includes a MOCK-labeled navigation appendix for absent negative/external/mixed cases. Original file/hash links are real bundle links. Runtime API responses are MOCK. No Owner data/runtime/provider was touched.
- 16 final successful screenshots and 4 WebM videos are in `evidence/docs-link-fix`; the original blocked reports are kept separately. `results.json` is the final 72 PASS run. The old `*-failure.png` files record earlier harness failures, not current product failures.
- Scoped oxlint is clean. The TypeScript result is recorded separately, at the end of this report.

Harness failures were retained: first selector matched both prose and pagination; second checks raced React article replacement and used an unencoded Unicode href selector; next attempt used a copied 5173 fixture default. Narrowed prose selection, rendered article waits, encoding-independent hash selection and explicit 5175 origin resolved these test issues. Initial implementation helper was launched from ui with repo-relative paths and failed before source mutations; reapplied at repo root and removed only its empty helper directory. Initial scoped lint warning from a control-character regex was corrected to explicit string checks. These failures were not hidden or interpreted as app success.

Follow-up: review the three source files independently and rerun the final release gates. The mobile architecture clipping is a separate graph follow-up, documented earlier.

Final TypeScript: npx --no-install tsc -b exited 0 after last source change. Machine evidence: docs-fix-executor-result.json; three final SHA256 hashes recorded. Original Handbook prose independently matches generated bundle bodies.
