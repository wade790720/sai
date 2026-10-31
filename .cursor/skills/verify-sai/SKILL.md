---
name: verify-sai
description: "Drive Sai's V4 web UI against an isolated local runtime (never :8787, never real data/) the way a user does — launch, doctor, ask on home, navigate dock views — and capture proof. Use when proving a UI or runtime behavior change in this repo."
---

# verify-sai

Drive the **Sai V4 shell** (`/`) against a disposable runtime. Agents read this cold mid-task. Prefer this skill over inventing ad-hoc browser steps.

Hard rules (TEST-ISOLATION-001/002):

- Never start or stop the Owner runtime on `127.0.0.1:8787`.
- Never set `SAI_ROOT` to this checkout's real `data/`.
- Never drive an instance you did not launch with the helpers below.
- Prefer `--mock` (free, fixed replies). Use `--sandbox` only when the feature needs scripted demo content. Live keys are out of scope for this skill unless the feature file says **【正式】** and the human opts in.

Default ports: runtime `8799`, UI `5199`. Override with `VERIFY_RUNTIME_PORT` / `VERIFY_UI_PORT` if busy. Evidence stays under `.cursor/skills/verify-sai/artifacts/<run_id>/` and **survives cleanup**.

## Launch

From the repo root (Git Bash or any shell that has `python`, `node`, `npx`):

```bash
export VERIFY_RUN_ID="${VERIFY_RUN_ID:-$(date +%Y%m%d-%H%M%S)-$$}"
.cursor/skills/verify-sai/scripts/launch.sh
```

What it does:

1. Creates `$TEMP/sai-verify-$VERIFY_RUN_ID` as `SAI_ROOT` (empty data).
2. Starts `python -m sai.runtime.server --port $VERIFY_RUNTIME_PORT --mock` with `SAI_REQUIRE_ISOLATED_ROOT=1` and `SAI_ALLOWED_ORIGINS` including the UI origin.
3. Starts Vite: `VITE_SAI_API=http://127.0.0.1:$VERIFY_RUNTIME_PORT npx vite --port $VERIFY_UI_PORT --strictPort` in `ui/` (autostart off — you already started the runtime).
4. Writes PIDs and paths to `$SAI_ROOT/.verify/run.env`.
5. Waits until `GET http://127.0.0.1:$VERIFY_RUNTIME_PORT/v1/status` returns JSON with `"ok": true` **and** the UI answers on `$VERIFY_UI_PORT`.

Ready means `/v1/status` is ok **and** `http://127.0.0.1:$VERIFY_UI_PORT/` returns HTML. A process listening alone is not enough.

Teardown: `.cursor/skills/verify-sai/scripts/cleanup.sh` (uses the same `VERIFY_RUN_ID` / `run.env`).

## Doctor

```bash
.cursor/skills/verify-sai/scripts/doctor.sh
```

Read-only. Pass when all of these hold:

- `run.env` exists for this run and lists runtime/UI PIDs that are still alive.
- Runtime port ≠ `8787`; UI port ≠ Owner's usual `5173` if that is bound to the real stack (default verify UI is `5199`).
- `GET /v1/status` → `ok: true`, and `SAI_ROOT` in the process env is under the temp verify root (not the checkout `data/`).
- `prefer_mock` is true when launched with `--mock`.

If anything looks off, run doctor before driving. Do not fall back to `:8787`.

## Drive

1. Read `features/README.md`, then the feature file for the journey.
2. Seed browser localStorage as the feature says (usually `sai.firstRun.done=1`, `sai.ui.locale=en` for stable English ARIA names used in e2e).
3. Prefer Playwright with **role + accessible name** (see `ui/e2e/*.spec.ts`). Helper for the seeded home-ask journey:

```bash
.cursor/skills/verify-sai/scripts/drive-home-ask.mjs
```

Harness notes:

- Channel: installed Edge (`channel: 'msedge'`), same as `ui/playwright.config.ts`.
- Base URL: `http://127.0.0.1:$VERIFY_UI_PORT` (use `127.0.0.1`, not `localhost`, so you do not hit a different Vite on `[::1]:5173`).
- Stable handles: `textbox` name `Ask Sai…`, `complementary` name `Sai's answer`, `navigation` name `Main navigation`, dock buttons by visible name (`Home`, `Knowledge`, `Chat`, …).

HTTP-only checks (status, library job JSON) are allowed as **side-effect** proof after a UI action, not as a substitute for the user path when the feature is UI-facing.

## Evidence

For each proof:

- Directory: `.cursor/skills/verify-sai/artifacts/<run_id>/<feature-id>/`
- Capture: the user action **and** the resulting state (ARIA snapshot + screenshot with Sai chrome visible; for mutations, a second read of stored state or UI).
- Record `feature-id`, entry point, runtime port, and `SAI_ROOT` in `meta.json`.
- Mocks: `--mock` / `--sandbox` are production boundaries for providers; still observe UI/API side effects (thread list, status toast, shelf rows). Do not trust a button label alone.

Proof standards: real user path; no internal test-only setters as the only proof; side effects checked; cleanup must not delete this directory.

## Cleanup

```bash
.cursor/skills/verify-sai/scripts/cleanup.sh
```

Kills only the PIDs recorded in that run's `run.env`. Removes the temp `SAI_ROOT`. **Does not** delete `.cursor/skills/verify-sai/artifacts/`.

Never `pkill -f sai.runtime` or kill by window title.

## Helpers

| Script | Purpose |
|--------|---------|
| `scripts/launch.sh` | Isolated runtime + Vite; writes `run.env` |
| `scripts/doctor.sh` | Read-only health of this run |
| `scripts/cleanup.sh` | Tear down this run's processes + temp root |
| `scripts/drive-home-ask.mjs` | One mapped feature: ask on home → answer panel |

All scripts expect to run from the **repo root** unless noted. They source `run.env` via `VERIFY_RUN_ID` or `VERIFY_RUN_ENV`.

## Feature map

See [features/README.md](features/README.md). Keep the map honest with `/maintain-verification-skill` when UI labels or flows change.
