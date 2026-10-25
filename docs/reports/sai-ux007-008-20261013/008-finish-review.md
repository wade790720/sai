> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-ux007-008-20261013\`

# SAI-UX-008 independent finish review

Reviewed 2026-10-13. Scope: Settings presentation and evidence only. Disposition: **FIX + RECAPTURE**, with an independently assessed **90/100**. The implementation exceeds the numeric threshold, but the bounded finish items below should be resolved before packaging Owner review. This is not Owner Product PASS, Chief Architect FINAL PASS, or Done.

## Score

| Dimension | Score | Evidence and deduction |
|---|---:|---|
| Information architecture and cognitive load | 23/25 | Three familiar categories remain; common controls precede diagnostics; row hierarchy removes boxed-card density. General retains necessary cost/privacy detail, although English remains a substantial first-screen read. |
| Operation efficiency and context continuity | 18/20 | Existing category URLs, Back/Forward, modal containment, Escape, nested model chooser and opener focus are covered by the four-context QA. Sidebar comparison deliberately returns to the default layout on category navigation; it is a comparison, not a persistent user preference. |
| Micro-interactions and state feedback | 19/20 | Pending retains confirmed value and blocks repeat action; acknowledged save, rollback/error, unknown/read-again and process-versus-connection are distinct. ARIA status/alert and reduced-motion overrides are present. Desktop saved capture framing does not show the success message. |
| Visual consistency and finish | 12/15 | Shared Home rail, topbar, ground, violet focus, hairlines, type scale and restrained rows match the accepted Home/006 world. Redundant heading eyebrows violate the explicit craft-floor refusal; slight error/recovery text crowding remains. |
| Accessibility and cross-device resilience | 14/15 | 44px controls, named switches, modal semantics, visible focus, return focus and reduced motion are supported by source and QA. All 48 screenshots render usable layouts with no horizontal overflow. Mobile is browser emulation, not real hardware validation. |
| Emotional experience and details | 4/5 | Calm copy, visible consequences before action, low-frequency disclosure and direct recovery preserve user control. Minor finish/evidence defects prevent full marks. |
| **Exact weighted total** | **90/100** | **23 + 18 + 19 + 12 + 14 + 4 = 90** |

This is the supplied Sai internal rubric, not a user-study score.

## Bounded finish findings

1. Remove the redundant `Settings/設定` paragraph above each page heading (`ProviderKeysPage.tsx`, `sai-settings__page-name`) and the `AI ENGINE/AI 引擎` paragraph above the provider drawer title (`ProviderControl.tsx`). The direction already communicates Settings through navigation and the title communicates the selected task. `craft-floor.md` explicitly states that a kicker/eyebrow above a heading is a ban. Keep account usage and last-answer labels: these name data, rather than decorate a heading. This is a presentation-only fix.
2. Recapture `desktop-en-saved.png` and `desktop-zh-TW-saved.png` with Web Search's Saved/已儲存 message in the viewport. Current screenshots visibly show the earlier YouTube failure and the confirmed Web switch, but the success message falls below the frame. QA establishes the state; those two PNGs do not visually establish their named success state.
3. Recapture `mobile-en-advanced.png` and `mobile-zh-TW-advanced.png` after scrolling the drawer body to the expanded diagnostics. The open caret is visible, but diagnostic values are below the viewport (only the Endpoint label begins at the Chinese frame edge). Preserve one ordinary drawer capture to show initial composition.

No rebuild, new palette, API change or backend redesign is warranted. The English key placeholder truncates in its input, but the complete leave-blank/keep-current-key instruction is repeated visibly before the actions; this is not material meaning loss or a security defect.

## Visual inventory actually inspected

Individually opened each of the **48 PNG files once** in `evidence/008-gate`: all combinations of `desktop-en`, `desktop-zh-TW`, `mobile-en`, `mobile-zh-TW` with `advanced`, `check-error`, `disconnected`, `drawer`, `engines`, `general`, `runtime`, `save-error`, `saved`, `saving`, `sidebar`, `unknown`. None is black, blank, a wrong page, or malformed. Named states are recognizable except the four framing limitations above. Vertical continuation in the ordinary General/Engines captures is normal viewport scrolling, not evidence of inaccessible content. Mobile dock and desktop rail remain coherent.

Compared all four `evidence/before/*-settings.png` captures. Before: separate cyan identity, boxed controls, a second navigation shell and small language controls. After: accepted Home frame and violet selection, quiet divided rows, consistent touch sizing, explicit unknown/pending/saved/error, and disclosures before permission changes.

Also visually inspected `before/desktop-en-home.png`, `before/desktop-en-knowledge.png`, `before/mobile-zh-TW-home.png`, and `before/mobile-zh-TW-knowledge.png`. These support shared ground, navigation, language controls, low-density composition and violet cognition accents. No shipping raster or generated visual asset was introduced by this Settings extension; it is code-led.

## Hard-gate assessment and limits

| Supplied hard gate | Assessment within this review |
|---|---|
| Docs source/deep-link integrity | Outside this 008-only review; no Settings finding implicates Docs authority. Do not use this report to certify 007. |
| Settings storage, permission, API-key safety | PASS on supplied QA and inspected source. Password/autocomplete-off, masked configured hint, draft clearing after existing ACK, original key endpoint/payload and confirmed-state preservation remain explicit. Synthetic fixture key only. |
| Keyboard and mobile critical actions | PASS on four-context QA: focus trap, reverse Tab, nested Escape, chooser selection, opener return and 44px checks. Mobile emulation qualification applies. |
| Errors/unknown/failure remain visible | PASS. Unknown replaces a boolean switch with reread; failures do not claim saved; running and disconnected can coexist. |
| zh-TW/en completeness and major clipping | PASS for scoped UI. Both languages render; no horizontal content loss found. Four state screenshots require better framing for final evidence. |
| Unauthorized backend/runtime/model/governance change | No defect found in presentation source. Runtime API and reachability authority remain existing seams. Full repository boundary preservation is executor evidence, not independently rerun here. |
| Reduced motion | PASS on supplied four-context checks and inspected blanket transition/animation override. |

Read `AGENTS.md`, the complete user attachment, pinned Settings direction, craft floor, current Settings source, shared shell, Home CSS, Knowledge source, baseline manifest, baseline Settings source and `qa-results.json`. QA is explicitly **Actual Edge + MOCK API + mobile emulation**, with **45 passing checks in each of four contexts = 180/180**. It tests UI seams, not provider connectivity. `evidence/detector-008.json` contains `[]`; the detector was not rerun.

Executor reports 54 existing pytest checks PASS with isolation guards, TypeScript PASS, standard build PASS and scoped lint exit 0 with six pre-existing warnings. Those were not independently rerun by this fresh reviewer. The initial Windows sandbox replace/network failure and subsequent successful isolated rerun must remain in the executor record. Likewise, generated Knowledge restoration claims belong to the executor's hash/parsed-equality evidence.

The guarded scratch-runtime check was still underway when this review began; no completed live-runtime result was supplied or independently verified in this review. This report does not certify a real provider call, Owner :8787, real data, full runtime smoke, complete video delivery, Notion synchronization or final acceptance. Keep the ticket at **Review** after the bounded fixes and evidence recapture.
