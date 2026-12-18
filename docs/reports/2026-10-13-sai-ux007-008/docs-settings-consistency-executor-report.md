> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux007-008\`

# Owner follow-up: Docs / Settings consistency

Settings now follows the existing Docs visual reference: 1160px outer frame, 40px desktop gutters, shared top spacing and heading positions. Both use text tabs with 44px targets, 8px radii, identical typography and cognition selection. Shared layout variables live in `surface-shell.css`; mobile uses 20px gutters and the same tab row. Docs source disclosure remains keyboard-accessible and uses the existing Lucide overflow icon on narrow screens so English labels do not wrap to a second row.

Architecture presentation now uses Sai ground, text, hairlines, lavender selection and existing semantic status colors. Unselected labels retain full opacity. The redundant reading-guide row remains deleted on Architecture and Progress, checked in the Owner's in-app tab and in isolated browser tests. Graph stage membership, labels, relationships, curated positions, status derivation and selected detail content did not change.

## Actual evidence

`evidence/docs-settings-consistency/` holds 18 unaltered Edge screenshots at 1191px, 1440px and 390px, in zh-TW/en. Each locale/viewport captures Docs, Settings and Architecture. API responses are MOCK; mobile is viewport emulation, not physical device certification. Geometry JSON records Docs to Settings to Docs navigation in one tab and matches container x/width/padding, tab y/height/font/radius/selected background/padding, title x/y/font/line-height/weight and rail dimensions.

| Verification | Result |
| --- | --- |
| Route geometry, keyboard, source disclosure, deleted row, graph identity, reduced-motion | 192 PASS |
| Existing full Docs browser regression | 178 PASS |
| Existing full Settings browser regression | 180 PASS |
| TypeScript / final Vite build | PASS /1.52s |
| Repo oxlint, three changed TSX files | PASS |
| Valid layout detector at repo root | No findings |
| Independent finish review | ship, corrective consistency scope |

The first batch exposed an inherited mobile `margin-top:8px` on Settings navigation. Its explicit reset fixed the offset; `initial-failure.json` preserves the original result. The first sandboxed Edge launch failed; approved isolated launch succeeded. A detector run from the wrong root reported paths it could not reach, so it was discarded and rerun once at the repository root. An eslint run failed because the package was not installed, and nothing was installed; the repository's own oxlint then passed. Existing build chunk-size warnings remain.

## Boundaries and handoff

This correction introduces no backend, provider, knowledge authority or governance changes. Existing dirty Owner files are preserved, with hashes in `preservation.json`. A six-file before-source backup is under `ui/node_modules/.cache/docs-settings-consistency-baseline/`. Earlier sprint reports and evidence remain historical; this report supplements them without changing their scores.

Inherited mobile Architecture graph clipping caused by its existing minZoom/fitView remains unchanged; this report certifies matching color/layout, not a new graph interaction design. Existing graph technical footer and snapshot prose also remain. The separate `layout=sidebar` comparison is retained; default Settings uses the shared Docs frame. There was no commit, push, merge, Owner Runtime operation, Done or FINAL PASS. The work stays in Review for Owner visual acceptance.
