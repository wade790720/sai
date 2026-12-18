> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-release-001-fix-001\`

# SAI-RELEASE-001-FIX-001: Release gates cleared

All required UI release hard gates pass. The earlier blocked reports stay as they were. The Owner had already approved 007/008 and the final layout fixes. This fix adds no product capability, canonical prose, IDs, backend, CORS, Knowledge authority or personal-data contract.

Reviewed commits: `f6b3dca` (34 approved UI paths), `0a414418` (256 selected evidence and LivingDocs paths) and `8e0d46f` (4 bounded UI repair files). The independent Engineering report holds the full selected source hashes and the comparison with main. The source selection excludes the Owner server, the reset test, the context note, the Knowledge timestamp, env files and private data. The original 1141 changes are 30 tracked and 1111 untracked. A counts-only inventory separates source, docs, raw QA, private files and dependencies. The Claude worktree is active and kept, although its tracked status is clean.

| Required gate | Final result |
|---|---|
| Fresh independent engineering and API allow/deny | 112 PASS |
| Docs route repair, real source metadata | 72 Edge checks and 20 pure checks; all 24 original links resolve |
| Original prose and authority | Unchanged; zero implementation diff in SPEC, ADR, backend, API and Vite |
| Native browser to scratch Runtime lifecycle | 21 PASS; existing CORS; Start, Restart, reload, refresh, persistence, failure and retry |
| Actual recovery hint | 8 PASS; a failed real probe keeps the detail; a real HTTP success clears it |
| Final TypeScript, Vite, scoped lint, docs validate | PASS; inherited effect and chunk warnings kept |
| Five-route SPA late CSS order | 30 steps PASS at 1790/1440/390, zh/en, reduced motion, API MOCK |
| HUD, presence, explorer | 162/25/147 PASS |

The early ACK for Start and Restart can stay false after 900 ms. Bounded polling of the real process and HTTP state then reports running/Connected, with no fabricated success and no arbitrary wait. No backend fix was needed. The UI removes the stale spawned hint only after a real successful status probe.

Global malformed-HTTP security stays LIMITED. A clean snapshot of published main reproduces all 7 supplemental failures: 6 explicit AdGuard interceptions and 1 oversize status 0 with an unresolved transport cause. The independent reviewer found no UI release blocker, and the ordinary bounded read and Origin allow/deny checks pass. No security protection was disabled or bypassed. The inherited mobile Architecture clipping is a separate follow-up, with no graph algorithm redesign.

Root may do a normal merge and push after the final audit. Publication and cleanup had not happened at this gate checkpoint. There is no Chief Architect FINAL PASS, and the UX tickets stay in Review. The native services and scratch folders this run owned are cleaned up, and the Owner's :8787 was never used. The cleanup that follows requires the branch ancestry in remote main, a completed clean temporary worktree, explicit proof of an original-index-only transition and preserved hashes of the Owner's files and data. Do not discard the remaining raw QA or the private and unrelated changes.
