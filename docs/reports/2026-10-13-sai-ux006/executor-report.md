> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux006\`

# SAI-UX-006 Executor Report — Knowledge 3D Sphere Network

2026-10-13 · Codex, Visual Designer + UI/UX Engineer. **Internal engineering verification complete; acceptance remains Review pending Owner.** Stop at006. This is a visual and interaction prototype; real knowledge functionality remains Claude's next stage. No Done or FINAL PASS declaration.

## Delivered prototype

Knowledge's primary Universe/Galaxy surface now uses genuine Three.js / React Three Fiber sphere meshes with spatial depth, restrained connections and interactive camera controls. It occupies the existing `/knowledge` route. React Flow is not its primary visual. The original Concept reader and005 relationship/source assets remain accessible as secondary reading surfaces; no Concept/Claim/Evidence authority hierarchy was extended into a new 3D model.

Operational prototype: `http://127.0.0.1:5173/knowledge?network=mock`. Sparse comparison: append `&composition=constellation`. Normal existing-data view: `/knowledge`. Evidence archive: `http://127.0.0.1:8796/`; actual live Home/Knowledge side-by-side: `/comparison.html` on that archive. These are local services, not public deployments.

Click/tap a sphere to show a near-node summary on desktop or a light bottom sheet on mobile without leaving the scene. Drag or finger-drag rotates; wheel or two-finger pinch zooms; right-drag pans. Focus changes the real camera target; Close and Reset return to the overview. Accessible camera buttons and a searchable DOM node picker provide equivalent keyboard inspection. Arrow keys rotate, plus/minus zoom, Enter focuses selection and Home resets when the canvas region is focused. Selecting through the keyboard mounts the exact card, focuses its Close control, and Escape returns to the spatial region.

The permanent right Inspector and Enter control are removed from the primary surface. The original Inspector is disclosed only when a selected record needs details. Original Personal World operations remain available on demand through the existing panel and candidate route. A Domain's explicit View concepts action retains Galaxy navigation; Concept reading is an explicit action. Selecting a sphere alone never forces a 2D flow page. Original candidate IDs, payloads, provenance and governance handlers were preserved.

## Two 3D directions and Owner decision

| Direction | Actual prototype | Tradeoff |
|---|---|---|
| Concentrated volume | 18 authored MOCK spheres in a compact central volume, with real z-depth and lightweight links | Easier to feel the initial network as one whole; overlapping depth needs focus and label decluttering |
| Sparse constellations | Same material and identity, alternate manually authored spatial composition with generous group gaps | More separation, but spreads a small dataset across more space; portrait framing needs more distance |

Owner explicitly chose **concentrated initially**, with gradual sparse constellations considered after real data is organized. The default follows that answer. Both directions have actual desktop/mobile captures. Switching them is a presentation choice; there is no automatic grouping, classification, force simulation, relationship inference or knowledge-growth process. The later evolution described by Owner remains a product direction, not an implemented functional claim.

## Home audit and brand alignment

Before work, actual current Home and Knowledge desktop1440×1000/mobile390×844 English/Traditional Chinese screens were captured with Runtime and external requests blocked. Home used an effective `#0b0d12` ground, warm `#eeede9` text, restrained violet rims, quiet navigation, larger clear typography and open space. Knowledge had a separate blue-gray circuit-board material, dense chrome and a permanent right rail; mobile hid 3D behind a disclosure. Source and screenshots agree on that mismatch.

The new surface **imports and uses the existing Home tokens and CSS**, rather than copying another local palette. `sai-home`, Home rail/topbar/language classes, `home.css`, `homeUx.css` and `tokens.css` define its ground, text, font, spacing, borders, focus and reduced-motion behavior. Browser checks compare effective Home/Knowledge background, text, muted and font values exactly. The deep/rim material colors are drawn from existing `getCoreParams('idle')`; the lighter Knowledge renderer reuses existing Fresnel `NodeMaterial`. Home retains its single Sai Core. Knowledge spheres are knowledge objects and never impersonate that state carrier.

The circuit floor, sockets, stems, pulsing traces and permanently visible side controls recede from the main network. Light now earns selection/hover emphasis; it does not report certainty, activation or growth. A reserved spatial field protects heading, data notice and controls. Labels use the existing visual decluttering behavior, extended to avoid the intro/control bounds. DOM/font/size settlement triggers a further collision measurement for iframe layouts under demand rendering; hidden names remain available in the DOM list. Haze follows actual responsive camera distance so portrait sphere bodies remain visible. Details use the same quiet Home borders and typography.

Home/Knowledge comparisons were captured inside **one real browser window with two live local iframes**, not assembled from edited screenshots. Before/after comparisons are provided for desktop/mobile and both languages. `design-adherence.md` documents source alignment and inherited drift; no root PRODUCT.md/DESIGN.md or global token catalogue was fabricated or rewritten. This is a precise Knowledge redesign inside the established Home identity.

## Implementation and data boundary

Reused: installed Three.js/R3F/drei, original CameraRig/OrbitControls, Fresnel NodeMaterial, label declutter, existing scene view models, Home tokens/classes and original Inspector/governance/Concept reading. No dependency or lockfile change.

Added: `SphereNetworkView.tsx`, `sphere-network.css`, `scene/SphereCanvas.tsx`, `scene/sphereFixture.ts`, and a new bilingual `sphere` locale namespace. `KnowledgeUniverseApp.tsx` gains an additive spatial-view branch; its prior source lines remain present. `CameraRig.tsx` adds opt-in full orbit and accessible camera commands, preserving legacy defaults. `KnowledgeCanvas.tsx` exposes its existing declutter and lets the new stage reserve UI bounds. Source-based React checks and scoped Oxlint are clean.

Normal mode retains the existing scene identities and recorded edges with a uniform presentation transform and existing camera-fit helper. It does not compute similarity, cluster membership or new relationships. The MOCK fixture is separate, in-memory and visibly marked: 18 authored visual Concept-like nodes and23 illustrative connections; optional90-sphere density display is also explicitly MOCK. There are no synthetic Source/Evidence claims, media acquisitions, confidence assessments or workspace commits. All numeric geometry and shader values are presentation parameters.

Original canonical Universe→Galaxy/Domain→Concept→Claim→Evidence semantics remain unchanged. Universe/Galaxy stay spatial; actual Concept entry still unmounts 3D and opens its existing2D reader. No backend, API, schema, extraction, GraphRAG, graph engine, permission, Source Trust, Personal World governance or reset change. The current generated Knowledge example bytes are preserved. No Owner :8787 or real personal-data operation was performed.

## Verified results

| Check | Evidence and result |
|---|---|
| TypeScript/Vite | `npm --ignore-scripts run build`: PASS; latest visual-fix build Vite15.92s. Existing large-chunk warning retained. Export prehooks skipped to protect current Knowledge bytes. |
| Scoped lint | Oxlint on new view/canvas/fixture, opt-in CameraRig and KnowledgeCanvas: PASS, zero warnings/errors. |
| Regressions | Existing knowledge-merge, circuit-geometry and relationship-explorer147 assertion suites: PASS. No005 source adapter mutation. |
| Locale foundation | `pytest tests/ui/test_ui_i18n.py -q`:12PASS. A pre-existing Windows pyreadline destructor warning followed exit0; not a test failure. Prior locale values unchanged; only the sphere namespace added. |
| Browser primary gate | `evidence/final-qa.json`:110PASS, six complete contexts: desktop/mobile × en/zh-TW, plus two cold no-WebGL recovery contexts. |
| Pointer/touch | Actual sphere click/tap, mouse orbit/wheel/right-pan, finger-drag and two-finger pinch cause measured real camera changes. Complete recordings and camera coordinates in `operation-final/results.json`. |
| Keyboard | Real DOM node selection, committed-card focus, Escape return, arrow/zoom controls, 44px touch controls and explicit original-reader entry verified. |
| Motion/density | Reduced-motion CSS disabled/snap camera behavior verified; explicit90-sphere fixture with restrained labels tested. Demand render loop, bounded DPR and hidden-tab pause in source. No promise of native60fps or unbounded graph scale. |
| WebGL recovery | Actual WebGL context requests return null in cold tests; no canvas created; full node list/details still work; unavailable Focus/camera controls disabled; Home font and20px inset checked. |
| Original navigation | Universe→Galaxy→Concept retains original semantics, Concept has0canvases,005 source fixture remains recoverable, Home retains1Core. |
| Design review | One mechanical detector run produced `[]`. Independent finish reviewer inspected12actual captures; five material findings repaired and rechecked at bounded fix scope. Owner Product PASS remains pending. |
| Preservation |793pre-existing modified/untracked files inventoried and copied to ignored backup;786unchanged-file checks plus exact historical log prefixes and previous CURRENT_STATE fields verified. HEAD remains87986a08d6852bf934ab2b3b370434e51024d239. |

The browser matrix uses real Microsoft Edge Chromium, with mobile viewport/touch emulation. No physical handset, iOS Safari chrome/keyboard or native GPU performance certification. All Runtime and external traffic is blocked inside the screenshot/test/recording harnesses. Normal local preview retains its previously isolated Runtime configuration; Owner Runtime was not restarted or changed. No paid model/provider call occurred.

## Failure and repair record

Initial implementation had a missing JSX expression brace, corrected before its first valid build. Home nav translation keys were corrected to the actual Home namespace. Early screenshot attempts captured remounted WebGL before drawing/settlement; those remain historical and are excluded from final delivery. A mobile node list intercepted selected-record actions; selection now dismisses it, and keyboard entry uses exact mounted-card readiness rather than a guessed frame.

The independent visual review found five material gaps: portrait haze used nominal instead of actual camera distance; UI/labels collided with spatial content; cold fallback missed the shared font and horizontal inset; an unavailable Focus action stayed enabled; root/MOCK had a decorative eyebrow. The first repair verdict resolved four gaps but found late HTML label positioning still overlapped in the required iframe comparisons. A second, bounded repair measures collisions after DOM/font/size settlement and avoids redundant visibility writes; all four comparisons were recaptured. The repairs preserve authored geometry, authority and palette. Original findings and both bounded repair verdicts remain in `finish-review.md`（已封存：reports-evidence-archive/2026-10-13-sai-ux006/finish-review.md）. Updated media live in `comparison/`, `review-fixed/`, `fallback-final2/` and `operation-final/`.

The main visual-fix test completed four contexts/102checks, then a harness Node `innerWidth` reference failed during the first fallback. That incomplete fallback is excluded. A dedicated corrected cold-fallback run passed8checks across both languages; `final-qa.json` transparently combines the four complete primary contexts and two complete recovery contexts for110successful checks. Original partial JSON/failure trace remain. Earlier96successful checks are not added again to inflate coverage.

## Evidence, rollback and Claude handoff

`evidence/before/`: actual incumbent Home/Knowledge; `evidence/comparison/`: actual same-window before/after desktop/mobile en/zh; `evidence/review-fixed/`: final compact/sparse, selected/focus, dense/reduced and original-reader captures; `evidence/fallback-final2/`: cold recovery; `evidence/operation-final/`: complete untrimmed rawWebM and H264MP4 desktopzh/mobileen, with real camera-coordinate trace. Original failed/intermediate evidence retained separately. Notion receives native images, full operation files and this complete report.

Safe visual rollback: use `/knowledge?view=legacy` to inspect the retained previous spatial shell. A code rollback should remove only this task's added branch/import and new view/canvas/fixture/CSS/locale namespace, plus its opt-in camera/declutter changes, by comparing the saved baseline. Restore original dirty App/locale versions from `ui/node_modules/.cache/sai-ux006-baseline/` only if Owner explicitly requests rollback. Do not reset the checkout or discard other uncommitted work. Historical docs/log are append-only and must not be reverted wholesale.

Claude can later connect actual organized Knowledge to the established presentation seams under separate authorization. This visual prototype adds no ingestion/extraction, canonical graph runtime access, organization of larger datasets or semantic layout strategy. Existing system capabilities remain as documented in CURRENT_STATE; no overall backend capability claim is made here. Optional sparse presentation reflects Owner's future direction without pretending data has already been organized.

## Primary references

The established implementation, rather than a new graph stack, remains the authority for this prototype. [React Three Fiber Canvas](https://r3f.docs.pmnd.rs/api/canvas) documents the reused Canvas configuration and render-loop surface; [Three.js OrbitControls](https://threejs.org/docs/pages/OrbitControls.html) documents the reused camera interaction. [Obsidian Graph view](https://obsidian.md/help/plugins/graph) supplies the requested exploration reference. The actual 3D sphere material, brand tokens and hierarchy come from Sai source, not a claim that Obsidian supplies Sai's 3D architecture.

Completion sequence executed: verified→added CURRENT_STATE `ui.knowledge_sphere006` without altering previous fields→appended SAI-UX-006 via `scripts/devlog.py` to canonical LOG and mirror→`validate_docs: PASS`→regenerated docs bundle→preservation786unchanged files/history prefixes/HEAD PASS→`git diff --check` exit0. Historical Windows CRLF notices remain. The final label correction is supported by the four fresh comparisons and second bounded review; the 110-check aggregate is not represented as a rerun after that correction. No merge, commit or push. Keep SAI-UX-006 at **Review**, stop here and wait for Owner to see and accept the product direction.

## Subsequent Owner-authorized publication — 2026-10-13

Owner subsequently requested `commit/push`. UI implementation and WORLD-UI-002/SAI-UX-005 presentation dependencies were committed as [779d840](https://github.com/wade790720/sai/commit/779d840bbea996511c916a934e7117920aa4a212) and normally pushed to `codex/sai-core-contextual-hud`; remote SHA readback matches. Exact selected Git-index snapshot passed TypeScript/Vite2.17s, relationship147 assertions, knowledge-merge/circuit-geometry and12 i18n tests. Reports/screenshots/final operation clips were included; redundant automatic raw QA recordings remain local. Publication evidence is in `publication-verification.json`, `publication-remote-proof.json` and `publication-manifest.json`.

Unrelated Runtime/reset changes, generated Knowledge timestamp and pre-existing personal-context note were excluded from the commit; all owner working bytes retained. The published CURRENT_STATE/docs bundle were generated from selected canonical data without overwriting owner working files. Historical report log whitespace remains captured. The original delivery report above describes its earlier no-push checkpoint; this publication note supersedes that checkpoint only. Existing Owner visual acceptance recorded separately in Notion is preserved; independent technical review remains separate. Review retained, no merge, no new product work or FINAL PASS.
