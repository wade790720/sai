> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# SAI-UX-005 Browser QA — final disposition

Internal engineering gate passed after repairs. Review remains pending Chief Architect/Owner; this is not FINAL PASS.

Microsoft Edge Chromium: desktop 1440×1000; mobile 390×844 with touch events; zh-TW/en; normal and reduced-motion; keyboard graph/list, filters, datasets, record inspection and visible focus return. Physical Safari/browser chrome/soft keyboard were not tested. All source documents in the source demo are explicitly synthetic MOCK.

The first batch (`evidence/005-after`) produced 172 assertions, 164 PASS: four real graph keyboard selection failures and four harness errors that counted candidate issue inspection as adopted graph. Graph selection was fixed with controlled selection-only callbacks; adopted graph counts were scoped correctly. A screenshot review also found collapsed graph height despite mounted DOM; the viewport now has definite 370/300px height and actual SVG paths.

The next main batch (`evidence/005-final/qa-results.json`) has 196 assertions, 192 PASS, four failures: deep Source Escape returned focus to the original reader entry above the viewport. The fix scrolls the committed entry into view before focus. The targeted four-context recheck (`evidence/005-exit-final/qa-results.json`) passed 20/20, with visible/focused entry and successful reopen. Thus 212 successful assertions are evidenced; overlapping checks are not distinct product capabilities. The 196-assertion historical file retains its four failures and must not be represented as all green.

Verified paths: one/two-hop traversal; Source/Domain filtering and bilingual aliases; node/edge keyboard inspection; no graph Delete/authoring; recorded HYPOTHESIZED/UNKNOWN, strength and confidence distinctions; shared/opposed Claim/Evidence attribution; full MOCK video/article material; missing Source; no-transcript source; undecided candidate exclusion; dataset scope separation; existing seed backlink mismatch; reader entry/exit; WORLD002 Inspector; Home's single Core/input; original /map and /docs. No page exceptions, Owner :8787 requests, provider requests or Runtime writes occurred in 005. Blocked Google Fonts/AdGuard resources were separately recorded. Local fixture-ready measurements around 1.78–2.06s are not a production performance guarantee.

An additional Inspector style recheck (`evidence/002-visual-final/qa-results.json`) passed 56/56 after the scoped heading/icon changes, without mutation. Original failures/screens/videos remain. Actual final media are in `005-final/`, repaired focus proof in `005-exit-final/`, decoded clips in `005-final/clips/`, source projection in `005-final/source-comparison.json`. Do not use `005-after` as final visual delivery.
