> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux-round2\`

# Round 2 source and scope audit

Read the latest SAI-UX-EPIC-001, WORLD-UI-002 and SAI-UX-005 through the connected Notion account, including the new Chief Architect sprint-1 independent review. Read AGENTS.md, authoritative SPEC, CURRENT_STATE, relevant append-only LOG entries, DECISIONS, Core Charter and relevant source/model/runtime seams before editing.

The read-only remote check `git ls-remote origin refs/heads/codex/sai-core-contextual-hud refs/heads/main` returned:

- UI branch: `87986a08d6852bf934ab2b3b370434e51024d239`, equal to local HEAD.
- Main: `52f45eaafa20f6d20be1023e279a02242436477c`.
- Initial implementation parent: `b6ec2ae73a437c23dbe8b6656e9febeefc74343b`.

No fetch, checkout, merge, commit or push was performed. Six tracked dirty files and the untracked reset test were copied to an ignored backup; 300 prior dirty/untracked files were hashed in evidence/baseline-preservation.json. Logs will be checked for their exact original byte prefix and unrelated canonical fields retained.

WORLD-UI-002 retains its original Personal World Epic parent; SAI-UX-005 retains the UI Epic parent. No scope expansion or requirement/SPEC conflict was found. This round extends `/knowledge`, preserving the 3D overview and DOM Concept depth, the shared Personal Universe hook, candidate stable IDs and existing human governance. No second authority store, schema or backend contract is introduced.

The current generated Knowledge bundle is an exported curated example, not the activated personal Knowledge store. Runtime APIs expose sources/search/candidates, but no complete canonical semantic graph bundle. K-003B extraction is a protocol seam. VIDEO medium does not mean a transcript was acquired. The UI must disclose these limits and distinguish recorded source association from matching Claim/Evidence support. Two seed Evidence claim-reference mismatches are documented in 005-reference-comparison.md（已封存：reports-evidence-archive/2026-10-13-sai-ux-round2/005-reference-comparison.md） and must remain visible rather than silently repaired.

The old preview was no longer serving at the start of resumed work. Default-sandbox Vite became unreachable externally; it was stopped through its own session and a scoped approved Vite was started with `SAI_AUTOSTART=off` and `VITE_SAI_API=http://127.0.0.1:8792`. No request was made to Owner :8787. Initial backend regression had 124 passes / 3 Windows sandbox loopback failures (WinError10013); a scoped rerun kept pytest's isolation guard and passed all 127. Source-only Knowledge/i18n baseline passed all 38. Browser startup and connection failures remain in the QA evidence.

Preservation checking subsequently caught the layout/export regression test indirectly overwriting the generated Knowledge bundle timestamp. It was traced to that test's subprocess rather than Vite or agent source changes. Only generated_at differed; both observed versions were retained, the original bytes restored, and the test output redirected to pytest's temporary directory with an explicit working-bundle preservation assertion. Six layout/export tests passed after the fix, and all 299 preservation checks passed. This is a test-isolation repair, not a Knowledge content or exporter contract change.
