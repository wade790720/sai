> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# Sai UI/UX round 2: review evidence

Scope: WORLD-UI-002 to SAI-UX-005. This archive is local, uncommitted work. It does not represent Chief Architect approval, Owner acceptance, Done or FINAL PASS.

## Task and source references

- [UI Epic](https://app.notion.com/p/3f756cf4ab0381f09720f98f472b307d)
- [WORLD-UI-002](https://app.notion.com/p/3e356cf4ab0381ca98cbdf34e2dcf92f)
- [SAI-UX-005](https://app.notion.com/p/3f756cf4ab03810ca90feb31e1fabecd)
- Source audit: source-audit.md
- Two Explorer options and primary references: 005-reference-comparison.md（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-reference-comparison.md）
- MOCK source/provenance test plan: 005-fixture-plan.md（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-fixture-plan.md）

## Before evidence

`evidence/002-before/` contains desktop 1440×1000 and mobile 390×844, zh-TW/en, static curated example only (Runtime blocked). `evidence/002-before-dense/` repeats those viewports over the actual isolated Runtime's synthetic dense records. Full screenshots, DOM measurements and WebM recordings are retained.

The small static bundle did not reproduce the original long-list defect. The dense MOCK Runtime fixture did: mobile Inspector top 4218px, object list 3997.5px, viewport height 844px. Desktop's capped list kept Inspector visible. Report those measured differences, not a universal 4000px claim.

## Data and isolation

Preview is http://127.0.0.1:5173 with Runtime auto-start disabled. The independent MOCK Runtime is :8792, with SAI_ROOT under `ui/node_modules/.cache/sai-ux-round2-runtime` and an isolated workspace ID; the launcher enforces SAI_REQUIRE_ISOLATED_ROOT. Its own existing Candidate/Domain/Placement stores supply governance tests. The run needs no copied personal data, external extraction, model generation or Owner :8787 request.

The generated Knowledge seed remains a curated example. The delivered Explorer demo is an explicit presentation-only MOCK fixture, with synthetic source text and actual recorded fixture references. Neither mode is a newly authoritative Knowledge store. Missing sources/transcripts, inconsistent Evidence attribution and unknown fields remain visible.

## Preservation and incident record

The initial six dirty tracked files and untracked reset test are backed up in ignored cache; 300 prior files are hashed. The preservation check compares all unchanged original files, exact log prefixes and all prior CURRENT_STATE fields. Generated docs are rebuilt only through the canonical script; the Knowledge export prehook is skipped.

A regression test indirectly invoked the Knowledge exporter in a subprocess and changed the working bundle's generated_at timestamp twice. Structural JSON comparison showed only generated_at changed. Both observed files were retained in ignored backup and the original snapshot was restored byte-for-byte. The responsible test now calls the same exporter with OUT patched to pytest's temporary directory and asserts the working bundle remains byte-identical; all six layout/export tests passed after this fix. Knowledge content and every original uncommitted field are intact.

Initial Windows sandbox loopback/build-preview connection failures are retained. Backend regression rerun used scoped approval without weakening pytest data/network isolation: 127 passed. Source-only Knowledge/i18n baseline: 38 passed.

Both stage engineering/browser gates have passed after documented repairs. WORLD-UI-002 and SAI-UX-005 remain Review; execution stops at 005. Open `http://127.0.0.1:8794/` for before/after media and links, or `http://127.0.0.1:5173/knowledge?concept=concept.scarcity&explorer=demo` for the operational MOCK prototype. Full reports: `WORLD-UI-002-executor-report.md`, `SAI-UX-005-executor-report.md`. Browser final disposition: `005-browser-qa.md`. Chief Architect independent review and Owner product direction are pending. Work on 004 did not start, and nothing was merged, committed or pushed.
