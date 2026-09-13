# Sai Current State

**Last Updated:** 2026-09-13T11:50:00+08:00  
**Spec Version:** 0.1

## Current Phase

Sai v0.1 Foundation — Core loop + Cognitive Map UI shell + Continuity protocol

## Working

Verified at least once during project history (re-check after major changes):

- Python package layout under `sai/` (filesystem exists)
- Deterministic Universe Router config in `config/sai.yaml` (filesystem exists)
- WorldState schema (`sai/world/world_state`)
- Interrupt Manager levels L0–L3
- Episodic memory SQLite path under `data/memory/`
- CLI entry: `python -m sai` (doctor / run / status / memory / etc.)
- Pytest suite under `tests/` — previously reported **14 passed**
- UI Vite project under `ui/` — previously reported `npm run build` **SUCCESS** after Cognitive Map redesign
- Continuity docs + `scripts/devlog.py`
- Historical session backfill into `docs/LOG.md` / `data/dev/executions.jsonl` (entries labeled **BACKFILL**)

## Partial

- LOL Live Client Data integration: code exists with MOCK fallback; live game path depends on Riot client
- Local OpenAI-compatible model adapter: code exists; depends on local endpoint availability
- Universe content (knowledge / skills / agents): scaffolding present, thin implementations
- Learning Engine: decision records + stats; no automatic outcome inference
- UI ↔ Python live binding: not connected; UI uses MOCK API layer
- Progressive disclosure / graph polish: basic drill/select exists; deeper levels incomplete
- LOG file order: bootstrap entries appear before BACKFILL block; sort by timestamp when reconstructing chronology

## Mock

- UI `src/lib/api.ts` snapshot / chat / events — **MOCK**
- UI Cognitive Map graph dataset — **MOCK**
- UI timeline scrub WorldState history — **MOCK** (reuses current snapshot)
- LOL API unavailable path — **MOCK fallback**
- Model Router when no provider available — **MOCK provider**
- Hermes: out of scope / ignored per user direction (do not treat as required)

## Broken

- None formally tracked as currently broken at documentation bootstrap time
- Stale Vite ports (5173/5174) have previously forced alternate ports — environment issue, not Sai Core defect

## Not Implemented

- Real-time UI subscription to Sai WorldState / Event Bus
- Overlay / Voice interfaces (placeholders only)
- Automatic user-action / outcome inference
- Guardian proactive behaviors beyond restricted observe/suggest
- Knowledge Graph / model fine-tuning
- Trading Universe
- Electron / Tauri desktop packaging
- Authentication / multi-user

## Active Architecture

Python-first Sai Core with Perception → WorldState → Router → Universe → Decision → Interrupt → Memory/Learning.  
Config-driven routing and permissions under `config/`.  
Data/logs under project `data/` (not AppData for Sai-owned data).  
Continuity: `AGENTS.md` + `docs/*` + `scripts/devlog.py`.

## Current UI

React + TypeScript + Vite Cognitive Map (`@xyflow/react` + `motion/react`) as primary shell.  
Floating HUD / timeline / inspector / Ask Sai command layer.  
Philosophy: window into Sai's mind — **MOCK data**.  
`npm run dev` also auto-starts `python -m sai run --loop` (start_sai scripts removed).

## Current Models

Model Router with mock + optional local OpenAI-compatible + optional cloud adapters.  
No hard vendor lock-in in Core.

## Current Universes

- General — thin
- Coding — thin + router validation
- LOL — read-only coaching path with API/MOCK fallback
- Marketing — thin placeholder

## Highest Priority Next Steps

1. Keep continuity protocol mandatory for every session (`devlog.py` after work)
2. Wire UI API layer to real Sai status/world/events when ready (still label MOCK until verified)
3. Harden perception → WorldState → decision E2E under Guardian Mode
4. Expand Coding / LOL Universe value without polluting Core
5. Outcome capture CLI → Learning Engine feedback loop usability


---

Legacy format. Canonical data moved to `docs/source/`.
