# Sai UI — Cognitive Map Redesign

**Project path:** `C:\Users\Wade_TPE\Documents\Sai\ui`

## Technology

- React 19 + TypeScript + Vite
- `@xyflow/react` — cognitive map viewport / pan / zoom / custom nodes & edges
- `motion/react` — inspector & command layer transitions
- Lucide — icon-only controls
- Existing `src/lib/api.ts` mock abstraction preserved

## Dependencies added

- `@xyflow/react`
- `motion`

(`framer-motion` remains installed but unused by the new shell.)

## Primary files

```
src/design/tokens.css
src/design/motion.ts
src/features/cognitive-map/
  CognitiveMap.tsx
  CognitiveEdge.tsx
  graph-data.ts
  graph-layout.ts
  map.css
  nodes/{SaiCoreNode,SystemNode,UniverseNode,DataNode}.tsx
src/features/inspector/ContextInspector.tsx
src/features/timeline/SaiTimeline.tsx
src/features/command/SaiCommandLayer.tsx
src/features/system/SystemHUD.tsx
src/components/AppShell.tsx  (rewired to map-first shell)
```

## Interactions implemented

- Pan / zoom cognitive map
- Select Core / System / Universe / Data nodes
- Focus dimming (~28% unrelated) + related edge brighten
- Double-click Universe to drill; Escape to return one level
- Click canvas → overview (clear selection)
- Floating Context Inspector on selection
- Left timeline scrub (mock mind-state)
- Bottom Ask Sai command layer (expand / collapse, IME-safe Enter)
- Pause / resume observing
- Floating decision thought near active Universe
- Demo labels retained

## Known limitations

- Graph data is static mock (not live Sai backend)
- Timeline scrub reuses current world snapshot (no true historical WorldStates yet)
- Activity / Memory HUD tabs disabled
- Thought bubble position updates on select/center, not continuously during free pan
- Progressive disclosure level-1 children appear mainly when parent selected / drilled
- Old card/sidebar components under `src/components/` are unused leftovers

## Run

```bat
cd C:\Users\Wade_TPE\Documents\Sai\ui
npm run dev
```

Build verified: `npm run build` succeeds.
