> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# SAI-UX-005 Browser QA: final disposition

The internal engineering gate passed after repairs. Chief Architect and Owner review is still pending; this is not FINAL PASS.

Microsoft Edge Chromium: desktop 1440×1000; mobile 390×844 with touch events; zh-TW/en; normal and reduced-motion; keyboard graph/list, filters, datasets, record inspection and visible focus return. Physical Safari/browser chrome/soft keyboard were not tested. Every source document in the source demo is synthetic and labelled MOCK.

The first batch (`evidence/005-after`) produced 172 assertions, 164 PASS: four real graph keyboard selection failures and four harness errors that counted candidate issue inspection as adopted graph. Controlled selection-only callbacks fixed graph selection, and the harness now scopes adopted graph counts correctly. A screenshot review also found a collapsed graph height although the DOM was mounted; the viewport now has a fixed 370/300px height and renders SVG paths.

The next main batch (`evidence/005-final/qa-results.json`) has 196 assertions, 192 PASS, four failures: deep Source Escape returned focus to the original reader entry above the viewport. The fix scrolls the committed entry into view before focus. The targeted four-context recheck (`evidence/005-exit-final/qa-results.json`) passed 20/20, with visible/focused entry and successful reopen. That gives 212 passing assertions with evidence; some checks overlap, so the number does not count distinct product capabilities. The 196-assertion file keeps its four failures; do not report it as all green.

Verified paths: one/two-hop traversal; Source/Domain filtering and bilingual aliases; node/edge keyboard inspection; no graph Delete/authoring; recorded HYPOTHESIZED/UNKNOWN, strength and confidence distinctions; shared/opposed Claim/Evidence attribution; full MOCK video/article material; missing Source; no-transcript source; undecided candidate exclusion; dataset scope separation; existing seed backlink mismatch; reader entry/exit; WORLD002 Inspector; Home's single Core/input; original /map and /docs. No page exceptions, Owner :8787 requests, provider requests or Runtime writes occurred in 005. Blocked Google Fonts and AdGuard resources are recorded separately. Local fixture-ready times of about 1.78–2.06s say nothing about production performance.

An additional Inspector style recheck (`evidence/002-visual-final/qa-results.json`) passed 56/56 after the scoped heading/icon changes, without mutation. The original failures, screens and videos are kept. Final media are in `005-final/`, repaired focus proof in `005-exit-final/`, decoded clips in `005-final/clips/`, source projection in `005-final/source-comparison.json`. Do not use `005-after` as final visual delivery.
