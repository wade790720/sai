> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-release-001-20261013\`

# SAI-UX-008-VERIFY-001 — fresh independent Docs gate

Verdict: **BLOCKED** for SAI-RELEASE-001. This is an independent documentation reviewer result, not Chief Architect FINALPASS. Owner's approved Docs/Settings presentation is accepted; no waiting-Owner rescore is implied.

The release selection-manifest identifies published source HEAD `9dd0e8ea14a981fe5299ffa3efbd3b8a2a7f39ef` and main before integration `52f45eaafa20f6d20be1023e279a02242436477c`. Review read AGENTS, canonical SPEC/STATE, relevant ADR/LOG, bundle builder, selected Docs source, main diff, and manifest. No application source, canonical source, git, or personal data was changed by this reviewer. QA scripts and evidence were written only in this release report folder.

## Blocking B-DOCS-001: original document links open missing articles

Fresh actual Microsoft Edge at `http://127.0.0.1:5175` reproduced the same failure in English and zh-TW, desktop1440×844 and mobile390×844. Runtime APIs were explicitly intercepted MOCK; no Owner runtime or real provider was accessed.

1. Open `/docs` and activate its primary Handbook entry.
2. In original `docs/handbook/00-start-here/what-is-sai.md:66`, activate the link `why-sai-exists` (target `./why-sai-exists.md`; the page is [docs/handbook/00-start-here/why-sai-exists.md](../../handbook/00-start-here/why-sai-exists.md)).
3. Browser reaches `http://127.0.0.1:5175/docs/handbook/why-sai-exists.md`.
4. Article displays “This document is unavailable. Choose an existing chapter from the contents.” (localized equivalent in zh-TW). The existing article is `/docs/handbook/why-sai-exists`.

`HandbookView.tsx` passes original Markdown anchors directly to ReactMarkdown; `:pageId` is looked up literally in `handbook.pages`, so a `.md` filename cannot resolve. Relative parent-directory prose links likewise have no route-aware mapping. The original prose is preserved, but its reading navigation is broken. This behavior is inherited from main; inheritance does not make the explicitly requested link verification pass. Evidence: `evidence/docs-independent-supplement/results.json` and four `*-prose-link.png` screenshots.

Minimal remediation for a separately authorized fix: add a route-aware Markdown anchor renderer resolving relative Markdown targets against the active page's `path`, map normalized paths through existing `handbook.pages` metadata to `/docs/handbook/<id>`, retain hash navigation, and leave external links unchanged. Preserve canonical Markdown verbatim. Verify sibling, parent-directory, hash, external, refresh and Back navigation. This reviewer did not implement the fix.

## Preservation and labels

Fresh filesystem/parsed-source audit:57/57PASS (`docs-source-preservation-independent.json`). SPEC and ADR remain unchanged from published HEAD; selected Docs files match the approved Owner checkout byte-for-byte. Generated parsed SPEC/STATE/ADR match canonical values, all179LOG records remain complete (display chronology is allowed), and all bundled Handbook/content bodies equal original files. The portal clearly calls its source viewer complete **parsed** local generated data, warns formatting differs from YAML/JSONL, and labels version/date snapshots as non-live telemetry. It does not claim byte-identical YAML/JSONL. Bundle builder establishes canonical provenance; generated bundle was not manually edited.

The graph's inherited detail wording “LIVE view — IMPLEMENTATION STATE” is ambiguous legacy wording, but the same page now explicitly says recorded CURRENT_STATE, not live telemetry, and its footer says snapshot/not live telemetry. Taken together there is no material new live-runtime claim. The builder's current-state label also remains implementation state.

## Separate followup: inherited mobile architecture clipping

Actual390px Edge shows graph nodes clipped left/right at `minZoom=0.55` (screenshots `390-*-architecture.png`, geometry in supplemental results). Exact minZoom and layout are inherited from main52f45ea; selected diff only changes palette/contrast and removes dimming. This is a separate graph UX followup, not a new release blocker: the graph remains pannable and canonical data/source/read routes remain available. Do not silently expand the approved palette scope into graph redesign.

## Scope limits

This is actual Edge automation and mobile viewport emulation, not physical-phone/screen-reader certification or user research. APIs are MOCK, documents are real release bundle/source. Native runtime verification belongs to the separate release reviewer. No claim of live external-provider success is made.

## Completed fresh browser evidence

Primary reading/navigation suite:178/178PASS in four locale/viewport contexts, with20screenshots and4short WebM videos. Coverage includes all retained Docs routes, Handbook exact original text, Mermaid, keyboard table scroll, chapter navigation, stable section URL/refresh, selected principle persistence, long-scroll Back/refresh/Forward restoration, source menu and full parsed-source viewer, overflow, visible focus and reduced-motion. Supplemental direct prose-link check:4/4FAIL; focus transfer:4/4PASS. The primary suite did not exercise prose links; its PASS does not override B-DOCS-001. Overall gate remains BLOCKED. Machine verdict: `docs-independent-gate.json`; tested paths: `docs-tested-paths.json`. QA origin allowlist mismatch on first supplemental attempts was corrected in evidence scripts, then fresh four-context checks completed. No application source changes.
