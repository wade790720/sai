> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\2026-10-13-sai-ux006\`

# SAI-UX-006 — Design adherence

Initial documenter inspection: 2026-10-13 08:08 Asia/Taipei; final correction rechecked at 08:13. Scope: the corrected `/knowledge` sphere-network presentation, compared with the actual incumbent Home world. This is source-based adherence documentation, not a new visual-system specification or an acceptance verdict.

The implementation inherits Home's effective palette, type, navigation, controls, and violet Fresnel material family. Its differences serve spatial exploration and inspection. The Owner chose an initial concentrated volume; sparse constellations remain a manual comparison and a possible later direction after real data can be organized. This report does not turn that surface choice into a system-wide composition rule.

## Authority and write boundary

The direction is [direction.md](direction.md). Visual authority is the rendered Home and its existing `ui/src/features/home/home.css`, `homeUx.css`, `coreStateParams.ts`, and `ui/src/design/tokens.css`. Canonical product/data contracts remain in `docs/source/*`; this report does not replace them.

Root `PRODUCT.md`, root `DESIGN.md`, and `.impeccable/design.json` are absent at inspection. No QUALITY BAR card or approved comp was supplied. Those are disclosed pre-existing documentation gaps. The precise code-led extension does not authorize a new brand, speculative tokens, a root design artifact, or unrelated drift repairs. Only this report is written by the documenter.

The document workflow in Impeccable's `reference/document.md` was used to extract observed colors, typography, layout, depth, shapes, and component behavior. Its new-world artifact generation does not apply to this ordinary extension; `reference/new-work.md` instead requires comparison with and preservation of the incumbent system.

## Colors

`SphereNetworkView.tsx` imports `tokens.css`, then Home's `home.css` and `homeUx.css`, and places the surface under the same `sai-home` class. This is direct inheritance, including cold route entry; it does not depend on visiting Home first. `sphere-network.css` declares no second local palette.

| Observed role | Effective source/value | Knowledge use |
| --- | --- | --- |
| Ground | Home `--sai-bg: #0b0d12` | Shell, spatial ground/fog, controls, disclosure panels, selection, recovery |
| Main text | Home `--sai-text: #eeede9` | Heading, selected name, active/hovered control text |
| Secondary text | Home `--sai-text-secondary: #b7b8c3` | Node names, ordinary controls, detail and recovery copy |
| Muted text | Home `--sai-muted: #9496a6` | Dataset notice, node count, pointer help |
| Quiet boundaries | Home `--sai-hairline: rgba(211, 213, 230, 0.1)`; strong: `rgba(211, 213, 230, 0.2)` | Hover fill, dividers, panel/control outlines |
| Violet interaction accent | Existing global `--sai-sem-cognition-soft: #c3b8ff` | Active rail, focus outline/caret, selected options, selected/hovered sphere and links |
| Sphere interior and ordinary rim | `getCoreParams('idle')`: deep `#14122a`, light `#b9aaff` | Existing `NodeMaterial` uniforms and ordinary links |
| Shared shell accents | Home active language fill `#242335`; active rail fill `rgba(155, 140, 255, 0.12)` | Existing language switcher and active Knowledge navigation |

The root token file also contains older defaults such as `--sai-bg: #020404` and `--sai-text: #e3e8eb`. Home's scoped overrides are the effective authority for this surface. The distinction is recorded rather than repaired. Existing blue/green/amber/critical semantic colors are not reassigned to Knowledge-object states here. Knowledge objects do not become Runtime status actors; Home's Core retains that role.

## Typography

The shared sans stack is `"Inter", ui-sans-serif, system-ui, sans-serif`; inspect identifiers use the existing `"JetBrains Mono", ui-monospace, monospace` stack. No font acquisition or new display face is introduced. Home's effective body/meta tokens are 15px/12px, with existing normal body weight 400.

| Element | Observed treatment | Relationship to Home |
| --- | --- | --- |
| Main heading | `clamp(26px, 2.5vw, 36px)`, weight 500, tracking `-.025em`, balanced wrapping; 26px at widths ≤900px | Same size/weight/tracking language as Home's presence headline |
| Sai wordmark | 21px, weight 500, tracking `-.025em` | Actual shared Home brand class |
| Navigation labels | 10px desktop; 11px at ≤640px | Actual shared Home rail-label class |
| Dataset notice / small help | 12px, line-height 1.7 | Home's quiet metadata scale, applied to Knowledge-specific copy |
| Node labels | 12px, line-height 1.5; 11px at ≤900px; selected weight 500 | Inherited font/colors with a spatially restrained scale |
| Actions / node list | 13px actions; 14px node-list text; 16px search input | Local component roles using the inherited font and colors |
| Selection / detail | 17px weight-500 selected title; 12px summary; 14px detail at line-height 1.7; 12px mono identifier | Existing title/body/meta relationship, adapted to brief inspection |

The original root/MOCK `KNOWLEDGE` / `知識` eyebrow is removed. Galaxy breadcrumbs remain meaningful navigation. Cold no-WebGL recovery now inherits the Home font through the direct token import; the supplied recovery gate records that same effective stack in both languages.

## Layout

The surface reuses the actual Home flex shell, navigation rail, body, top bar, wordmark, and language switcher classes. Desktop retains the 72px rail, 56×58px rail targets, and 64px top bar with 26px horizontal padding. At ≤640px, Home changes navigation to the bottom rail: 66px plus safe-area inset, 64×54px targets, and a 60px top bar with 12px horizontal padding. These are inherited, not approximated replacements.

Knowledge's composition is deliberately different from Home's centered Core/conversation composition: a top-left heading and truthful dataset notice frame one dominant open spatial field, with browsing and inspection disclosed on demand. There is no permanent right Inspector or Enter CTA in the new main view.

The corrected field has its own bounded region: desktop inset `146px 0 84px`; at ≤900px, `182px 0 82px`. Desktop intro uses 40px left/28px top inset, browse uses 32px right, and controls use 32px right/24px bottom. At ≤900px, intro/browse/list use the existing 20px content inset, controls center near the bottom, and selection becomes a bottom sheet with 16px side insets and 82px bottom clearance. Knowledge's 900px inspection adaptation and Home's 640px navigation switch serve separate layout concerns; neither breakpoint was silently replaced.

The field boundary prevents focused or dense spheres from entering the heading/browse/control regions. The existing `LabelDeclutter` now also reserves the intro, browse, and controls rectangles while prioritizing selected/hovered names and avoiding retained labels. Names omitted from the canvas remain selectable in the DOM node list. On-demand picker/options/details have bounded scrolling rather than forcing the whole viewport into a dashboard layout.

The final narrow correction accounts for HTML label portals committing after the demand-rendered canvas becomes still, including comparison iframes. The additional effect runs only under `.ks-stage`: a `MutationObserver` watches DOM/text/style/class changes, a `ResizeObserver` watches the stage, and `document.fonts.ready` schedules a fresh `requestAnimationFrame` measurement of settled label bounds. Repeated triggers coalesce into one pending frame. Visibility is written only when its value changes; observer/frame cleanup is present, and the original frame-based legacy path remains. This correction changes label presentation, not positions, names, topology, palette, or material.

## Elevation & Depth

Depth comes from actual R3F `sphereGeometry`, recorded/authored Z positions, camera parallax, the existing Fresnel `NodeMaterial`, quiet links, and distance haze. The material shares Core's dark-interior/luminous-silhouette family; it remains the simpler Knowledge shader without Core's noise, deformation, or Runtime-driven state animation. It is not a raster illusion or a duplicated Core.

`SphereCanvas` reads ground from the effective Home CSS and ordinary deep/light from Core's idle parameters. Its visual calibration is fixed energy `.2`, ordinary/hover/selected rim `.46/.65/.76`, dim/provisional/ordinary presence `.3/.5/1`, plus a small selected back-side glow (scale 1.09, strength .15). These are local presentation values, not new confidence, evidence, or Runtime semantics. Unselected links are thin (.65) and quiet (.24 opacity); selection emphasizes incident links and dims others.

The corrected haze uses the live camera-to-controls-target distance every frame: fog near `.95 × distance`, far `3 × distance`, with a minimum distance of 4. This follows responsive framing and orbit/zoom/focus instead of leaving portrait views bound to a nominal camera position. Camera fitting keeps the existing 42° field of view and adapts distance to the canvas aspect ratio.

HTML controls and panels use the Home ground and hairline boundaries without new panel box shadows or blur. Node labels alone add a restrained `0 2px 8px` ground-colored text shadow for legibility. Screenshots and clips are review evidence; no raster shipping asset was created or substituted for the sphere scene.

## Shapes

Shared rail controls retain Home's rounded 10px shape. Local icon/actions use 10px corners, browse/picker/options/selection/control groups use 12px, and node-list rows use 8px. These follow Home's existing restrained 8/10/12/16px family rather than introducing a new shape system. Interactive controls have 44px minimum targets. The signature geometry is an actual sphere; domain radius is .5, the first Concept sphere .36, and other Concept radii `.2 + importance × .1`. Size is presentation importance, not evidence strength.

## Components and motion

Navigation and language controls are the shared Home elements. Knowledge-specific buttons are local markup/CSS using inherited colors, type, focus treatment, and shape vocabulary. Transparent icons gain hairline fill and main-text color on hover; pressed options use violet text and hairline fill. The shared visible-focus treatment is a 2px violet outline, with 3px offset for ordinary controls; stage focus is inset. Search uses a 16px input and the existing violet caret. Selection provides one summary with Focus and record/detail access, then reveals longer content only on request.

Motion carries orientation, not activity spectacle. Shared navigation transitions retain the existing 200ms `cubic-bezier(0.22, 1, 0.36, 1)` treatment. Scene/focus transitions reuse the existing camera helper: 650ms smoothstep (`x*x*(3-2*x)`) with no overshoot; reduced motion snaps at 0ms. Full orbit enables pan, zoom, and rotate with damping `.08`, disabled under reduced motion. Arrow/plus/minus/Home keyboard controls and 44px DOM camera buttons provide additional camera paths. Reduced-motion CSS removes inherited animation/transitions; visible rendering is demand-driven and a hidden tab uses `frameloop="never"`. Sphere nodes receive no new autonomous breathing or growth animation.

In the cold no-WebGL path, the fallback is bounded to `min(440px, 100% - 40px)` and centered in the field; the mobile gate records 20px horizontal inset. The DOM list and Details remain usable. Focus and camera buttons are disabled when the WebGL support probe reports unavailable, so the cold recovery state does not promise an absent camera action.

## Data, composition, and preserved behavior

Normal mode uses the existing canonical/Runtime scene. Its center/scale transform is uniform, retaining identity and topology; the constellation option adds a uniform 1.3 scale. It does not invent relationships, clustering, distance meaning, or a graph algorithm.

The explicit MOCK fixture has 18 authored base positions and 23 illustrative connections. Its concentrated and sparse position sets are manual visual compositions. Dense mode displays 90 nodes by repeating the 18 labels/positions across five offset layers; it retains the authored base link pattern. This is a visual-density demonstration, not inferred domain organization, extraction, persistence, growth, or graph physics. The fixture scope/IDs and visible notices remain MOCK; composition and size do not confer knowledge authority.

`KnowledgeUniverseApp.tsx` sends only non-Concept, non-candidate-review depth into the new view. Universe/Galaxy remain 3D; original Concept reading remains 2D with its canvas unmounted. The exact candidate/governance branch and existing Inspector are retained. The options disclosure retains governance access and the original 005 Source/Claim/Evidence demo entry. No backend, API, schema, extraction, graph algorithm, or Source Trust change is introduced by this presentation work.

## Evidence and review limits

Source inspected: `SphereNetworkView.tsx`, `sphere-network.css`, `scene/SphereCanvas.tsx`, `scene/CameraRig.tsx`, Home `homeUx.css` / `home.css` / `coreStateParams.ts`, and global `tokens.css`; supporting inspection covered `scene/NodeMaterial.ts`, `scene/KnowledgeCanvas.tsx` label decluttering, `scene/sphereFixture.ts`, `adapter/camera.ts`, and the original branch in `KnowledgeUniverseApp.tsx`.

Final source readback compared SHA-256 hashes for all 13 inspected files with the initial documenter snapshot. Only `scene/KnowledgeCanvas.tsx` changed; its final hash is `e0d814adcca9a88b29c13b377c60c4cbe3d3f1f0240b344e503e29ef5211c32b`. The other 12 files, including every Home/token/material/fixture/control source above, were byte-identical. The changed label-measurement code was reread. The Home-adherence findings above therefore still apply to the final correction.

`evidence/final-qa.json`（已封存：reports-evidence-archive/2026-10-13-sai-ux006/evidence/final-qa.json） records **110/110 PASS**, zero failed checks: desktop en 26, mobile en 25, desktop zh-TW 26, mobile zh-TW 25, fallback en 4, fallback zh-TW 4. It combines the four complete `review-fixed` contexts and two complete `fallback-final2` contexts. The earlier incomplete fallback batch's harness `innerWidth` ReferenceError remains disclosed and excluded. Requests are recorded as empty. Mobile evidence is Edge touch emulation, not physical iOS/Android hardware. This documenter parsed the saved gate and inspected source; it did not run a new browser session or claim a fresh visual review.

`engineering.json`（已封存：reports-evidence-archive/2026-10-13-sai-ux006/engineering.json） now records the latest successful TypeScript/Vite build (15.92s), zero-warning scoped lint with `KnowledgeCanvas` included in its recorded scope, existing regressions, and 12 i18n tests. Its browser reference is the same 110-check final aggregate above. These are supplied engineering records, not tests rerun by the documenter. The 110-check aggregate retains the four complete main and two complete fallback contexts; the final label correction is additionally evidenced by the four recaptured comparison files and the reviewer's second bounded verdict, rather than being represented as a new 110-check browser run by this documenter.

The original five findings and first verdict in finish-review.md（已封存：reports-evidence-archive/2026-10-13-sai-ux006/finish-review.md） are preserved. Verdict pass 1 resolved fixes 1, 3, 4, and 5 while retaining fix 2 as partial for late comparison-frame label collisions. The same reviewer's appended verdict pass 2 opened all four newly captured `evidence/comparison/{desktop-en,desktop-zh-TW,mobile-en,mobile-zh-TW}-after.png` files at original dimensions and rescored only the outstanding fix 2 as **resolved**. It retained the other four resolved scores without reopening them, producing **disposition: ship for the five original repairs only**. No new full-surface review or detector pass is claimed.

| Original finding | Correction visible in inspected source / supplied gate | Independent bounded score |
| --- | --- | --- |
| Portrait sphere material | Live-camera haze updates; real sphere meshes and idle Core colors retained | Resolved, verdict pass 1 retained |
| Obstructed first viewport / labels | Bounded field, reserved UI rectangles, priority-based label decluttering plus DOM/resize/font-ready rAF settlement; final gate records field clearance and four final comparisons are recaptured | Resolved, verdict pass 2 |
| Cold fallback typography / inset | Direct tokens import and bounded fallback within `.ks-field`; both language gates record Home font and 20px inset | Resolved, verdict pass 1 retained |
| Unavailable Focus | Disabled when cold WebGL probe fails; recovery gate records disabled Focus and operational Details | Resolved, verdict pass 1 retained |
| Root/MOCK eyebrow | Standalone root label removed; Galaxy breadcrumb retained; final gate records no root MOCK eyebrow | Resolved, verdict pass 1 retained |

No Owner acceptance, Chief Architect acceptance, FINAL PASS, or whole-surface approval is asserted. Owner acceptance remains pending. The documenter only created/updated this report: no product source, global design artifact, canonical state, Git, or Notion change was made by the documenter. Documentation is complete for the final inspected source snapshot. Any later source correction requires rechecking this report before final handoff.
