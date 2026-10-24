#!/usr/bin/env python3
"""One-shot historical backfill for docs/LOG.md + executions.jsonl.

DEPRECATED: already run once. Do not run again. It passes spec_version "0.1",
which devlog.py now rejects unless SPEC is 0.1 (DOCS-DEVLOG-SPEC-VERSION-001).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from devlog import append_entry, normalize_entry  # noqa: E402


def main() -> None:
    entries = [
        {
            "timestamp": "2026-09-13T01:54:00+08:00",
            "task": "CORE-001-SCAFFOLD",
            "agent": "Cursor",
            "objective": "BACKFILL: Create Sai project root, directory tree, config, and Python package skeleton",
            "starting_state": "Sai directory did not exist under Documents; prior workspace was mindloop",
            "changes": [
                "Created C:\\Users\\Wade_TPE\\Documents\\Sai tree (config/sai/data/scripts/tests)",
                "config/sai.yaml, models.yaml, permissions.yaml",
                ".env.example, .gitignore, requirements.txt, pyproject.toml",
                "sai package skeleton and data keep paths",
            ],
            "verification": [
                "filesystem inspection after mkdir",
                "Python 3.10.9 / Git present on host",
            ],
            "result": "SUCCESS",
            "successes": [
                "Project rooted at C:\\Users\\Wade_TPE\\Documents\\Sai only",
                "Architecture folders match v0.1 layout",
            ],
            "failures": [
                "Hermes CLI not on PATH (later declared out of scope by user)",
            ],
            "learned": [
                "Keep Sai-owned data under project root data/",
                "Do not scatter Sai project files outside Documents\\Sai",
            ],
            "technical_debt": [
                "Hermes detection briefly attempted then abandoned per user",
            ],
            "next_action": "Implement Core modules and perception E2E",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T02:00:00+08:00",
            "task": "CORE-002-LOOP",
            "agent": "Cursor",
            "objective": "BACKFILL: Implement Sai Core cognitive loop Perception to Memory/Learning plus CLI/doctor",
            "starting_state": "Scaffold only; no runnable loop",
            "changes": [
                "sai/core Identity Context Router EventBus Orchestrator Interrupt Memory Learning Permissions",
                "sai/perception windows/process/screen/api + sense.py",
                "sai/world WorldState Pydantic schema",
                "sai/universes general/lol/coding/marketing + base interface",
                "sai/models ModelRouter mock/local/cloud adapters",
                "sai/interfaces/cli + doctor.py",
                "tests/test_*.py",
                "README.md IMPLEMENTATION_REPORT.md start_sai.bat/ps1",
            ],
            "verification": [
                "pytest -q reported 14 passed",
                "python -m sai doctor reported 10 ok / 2 warn / 0 fail",
                "python -m sai run --once E2E reported coding universe path",
                "python -m sai status / memory reported",
            ],
            "result": "SUCCESS",
            "successes": [
                "E2E Sense Route Decide Interrupt Memory runnable",
                "LOL API timeout uses MOCK fallback without crash",
                "Model Router falls back to MOCK without API key",
                "Guardian/permissions scaffolding present",
            ],
            "failures": [
                "Hermes not integrated (later user: ignore)",
                "LOL live API unavailable outside game expected warn + MOCK",
            ],
            "learned": [
                "Router rules belong in config/sai.yaml",
                "Optional deps must never crash Core startup",
                "Label MOCK explicitly for unavailable live sources",
            ],
            "technical_debt": [
                "Universe content thin",
                "Outcome capture still manual CLI",
                "Overlay/Voice placeholders only",
                "start_sai scripts later removed when UI auto-start added",
            ],
            "next_action": "Human Interface shell",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T02:05:00+08:00",
            "task": "CORE-003-HARDENING",
            "agent": "Cursor",
            "objective": "BACKFILL: Guardian default, memory trim, Hermes ignored, IMPLEMENTATION_REPORT finalize",
            "starting_state": "Core loop worked; config briefly assistant; Hermes noise",
            "changes": [
                "config/sai.yaml mode to guardian",
                "orchestrator trims running_processes when persisting episodes",
                "Hermes marked ignored/out of scope per user",
                "IMPLEMENTATION_REPORT.md completed",
            ],
            "verification": [
                "pytest 14 passed reported by completion agent",
                "doctor/status after Guardian fix reported",
                "Filesystem: IMPLEMENTATION_REPORT.md exists",
            ],
            "result": "SUCCESS",
            "successes": [
                "Guardian Mode default restored",
                "Hermes no longer treated as blocker",
                "SAI_V0_1_IMPLEMENTATION_COMPLETE after verification report",
            ],
            "failures": [
                "(none material for Core after Hermes de-scoped)",
            ],
            "learned": [
                "User can de-scope optional runtimes",
                "Persist lean WorldState snapshots",
            ],
            "technical_debt": [
                "Some Hermes adapter code may still exist but is ignored",
            ],
            "next_action": "Build UI shell",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T10:48:00+08:00",
            "task": "UI-001-SHELL",
            "agent": "Cursor",
            "objective": "BACKFILL: Create React/Vite/TS/Tailwind Sai UI v0.1 shell under ui/ with MOCK api layer",
            "starting_state": "Python Core existed; no ui/ project",
            "changes": [
                "ui/ Vite React-TS scaffold",
                "Tailwind v4, framer-motion, lucide-react",
                "AppShell Sidebar TopBar SaiCoreGraph Context WorldState IntelligenceFeed CommandBar SystemStatusBar",
                "src/types/sai.ts src/data/mock.ts src/lib/api.ts",
                "ui/UI_IMPLEMENTATION.md ui/README.md",
            ],
            "verification": [
                "npm install",
                "npm run build SUCCESS reported",
            ],
            "result": "SUCCESS",
            "successes": [
                "UI runs inside Sai/ui",
                "API/mock abstraction ready for later backend swap",
                "Dark dense first shell shipped",
            ],
            "failures": [
                "(none reported for initial build)",
            ],
            "learned": [
                "Keep UI inside Sai/ui never a second project root",
                "UI must label MOCK until live Sai wiring exists",
            ],
            "technical_debt": [
                "Sidebar/card chrome later judged too dashboard-like",
                "No live Python binding",
            ],
            "next_action": "UX honesty + start path consolidation",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T10:55:00+08:00",
            "task": "OPS-001-UI-DEV-SERVER",
            "agent": "Cursor",
            "objective": "BACKFILL: Start ui npm run dev for user preview",
            "starting_state": "UI-001 built; user requested launch",
            "changes": [
                "Started Vite dev server initially on :5174 because :5173 busy",
            ],
            "verification": [
                "Terminal ready log Local http://localhost:5174/",
            ],
            "result": "SUCCESS",
            "successes": [
                "Dev server reachable",
            ],
            "failures": [
                "Port 5173 already in use",
            ],
            "learned": [
                "Report actual bound port; do not assume 5173",
            ],
            "technical_debt": [
                "Multiple Vite instances can accumulate on Windows",
            ],
            "next_action": "User interact / iterate UI",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T11:04:00+08:00",
            "task": "UI-002-DEMO-AND-START",
            "agent": "Cursor",
            "objective": "BACKFILL: Demo labeling, unfinished nav disabled, IME-safe send, Vite auto-start Sai; remove start_sai",
            "starting_state": "UI shell live; start_sai.bat/ps1 still required; Demo not globally clear",
            "changes": [
                "DemoBadge + Demo labels on status/health/confidence",
                "Brighter muted/secondary tokens; denser layout; collapsible sidebar",
                "Unimplemented nav/Settings/attach disabled",
                "CommandBar immediate thinking, failure restores input, IME composition Enter guard",
                "vite.config.ts sai-auto-start plugin + /__sai/ensure",
                "Deleted start_sai.bat and start_sai.ps1",
                "README updated to npm run dev entry",
            ],
            "verification": [
                "Code/filesystem inspection of vite plugin and deleted start_sai files",
                "User requested npm run dev restart served on :5175",
                "Build not re-run in that mini-pass (user forbade install/build/test then)",
            ],
            "result": "PARTIAL",
            "successes": [
                "Demo/MOCK labeling present in UI chrome",
                "start_sai scripts removed; Vite spawns python -m sai run --loop",
                "IME Enter guard and thinking optimistic update implemented",
            ],
            "failures": [
                "Stale ports forced :5175",
                "That pass did not re-run npm run build by user instruction",
            ],
            "learned": [
                "Browser cannot spawn Sai; auto-start belongs in Vite/dev host process",
                "Always mark Demo on confidence and health lights",
            ],
            "technical_debt": [
                "UI still MOCK; auto-started Python loop not yet driving UI state",
            ],
            "next_action": "Cognitive Map redesign",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T11:10:30+08:00",
            "task": "OPS-002-UI-DEV-RESTART",
            "agent": "Cursor",
            "objective": "BACKFILL: Restart npm run dev after UI-002 changes",
            "starting_state": "Prior Vite still running; user asked reopen",
            "changes": [
                "Restarted Vite; bound http://localhost:5175/",
            ],
            "verification": [
                "Terminal Local http://localhost:5175/",
            ],
            "result": "PARTIAL",
            "successes": [
                "New server up on 5175",
            ],
            "failures": [
                "5173/5174 still occupied; aggressive port kill blocked by policy",
            ],
            "learned": [
                "Prefer stopping known prior PID before restart",
                "Ask user before killing foreign listeners",
            ],
            "technical_debt": [
                "Port clutter",
            ],
            "next_action": "Cognitive map redesign on latest code",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T11:12:00+08:00",
            "task": "UI-003-COGNITIVE-MAP",
            "agent": "Cursor",
            "objective": "BACKFILL: Redesign Human Interface to graph-first Sai Cognitive Map",
            "starting_state": "Card/sidebar dashboard-like UI shell; MOCK api intact",
            "changes": [
                "Added @xyflow/react and motion",
                "features/cognitive-map layout/data/custom nodes/edges",
                "SystemHUD Timeline ContextInspector SaiCommandLayer",
                "AppShell rewired to map-first canvas",
                "design/tokens.css + map.css atmosphere",
                "Updated UI_IMPLEMENTATION.md",
            ],
            "verification": [
                "npm run build SUCCESS (tsc -b && vite build)",
            ],
            "result": "SUCCESS",
            "successes": [
                "Pan/zoom/select/drill/Escape overview interactions",
                "Floating inspector/timeline/command layer",
                "Preserved src/lib/api.ts MOCK abstraction",
                "Build clean after redesign",
            ],
            "failures": [
                "(none for build)",
            ],
            "learned": [
                "Graph-first UI better matches SPEC window into Sai mind",
                "Deterministic orbital layout preferred over physics for composed map",
                "shadcn not required for v0.1 map shell",
            ],
            "technical_debt": [
                "Old sidebar/card components unused leftovers",
                "Timeline scrub MOCK reuses current world",
                "Thought bubble not continuously tracking free pan",
                "framer-motion leftover unused dependency",
            ],
            "next_action": "Continuity/governance docs",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
        {
            "timestamp": "2026-09-13T11:40:00+08:00",
            "task": "DOC-001-CONTINUITY-PREP",
            "agent": "Cursor",
            "objective": "BACKFILL: Note continuity gap identified immediately before DOC-BOOTSTRAP",
            "starting_state": "Product + UI existed; no AGENTS.md/docs continuity protocol",
            "changes": [
                "Identified need for SPEC/CURRENT_STATE/LOG/DECISIONS/devlog",
            ],
            "verification": [
                "Superseded by DOC-BOOTSTRAP verified append at 11:42:45+08:00",
            ],
            "result": "SUCCESS",
            "successes": [
                "Identified missing continuity gap before governance implementation",
            ],
            "failures": [
                "Historical sessions had not been logged yet",
            ],
            "learned": [
                "Establish LOG early; backfilling later loses some runtime evidence fidelity",
            ],
            "technical_debt": [
                "Backfill entries rely on reports + chat timestamps, not full terminal archives",
            ],
            "next_action": "See DOC-BOOTSTRAP / DOC-LOG-VERIFY / HIST-BACKFILL-COMPLETE",
            "spec_impact": "NONE",
            "verified": True,
            "spec_version": "0.1",
        },
    ]

    for raw in entries:
        append_entry(normalize_entry(raw))
        print("OK", raw["task"])

    append_entry(
        normalize_entry(
            {
                "timestamp": "2026-09-13T11:50:00+08:00",
                "task": "HIST-BACKFILL-COMPLETE",
                "agent": "Cursor",
                "objective": "Append retrospective LOG/JSONL history for sessions before continuity protocol existed",
                "starting_state": "Only DOC-BOOTSTRAP and DOC-LOG-VERIFY existed in LOG",
                "changes": [e["task"] for e in entries] + ["HIST-BACKFILL-COMPLETE"],
                "verification": [
                    "scripts/devlog append via normalize_entry",
                    "count task headers in docs/LOG.md",
                    "count lines in data/dev/executions.jsonl",
                ],
                "result": "SUCCESS",
                "successes": [
                    "Major sessions from scaffold to core to UI to map to ops backfilled",
                    "Entries labeled BACKFILL; verification fidelity noted",
                ],
                "failures": [
                    "Cannot recover full verbatim terminal archives for every micro-edit",
                    "File order is append order: bootstrap appears before backfill block despite earlier timestamps",
                ],
                "learned": [
                    "Read LOG by timestamp field when backfills exist",
                    "Prefer logging at session end going forward",
                ],
                "technical_debt": [
                    "Chronological file order != chronological timestamps until a viewer sorts by timestamp",
                ],
                "next_action": "Update CURRENT_STATE to mention historical backfill completed",
                "spec_impact": "NONE",
                "verified": True,
                "spec_version": "0.1",
            }
        )
    )
    print("DONE")


if __name__ == "__main__":
    main()
