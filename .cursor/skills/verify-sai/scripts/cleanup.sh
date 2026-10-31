#!/usr/bin/env bash
# Callers: verify-sai/SKILL.md Cleanup. Kills only PIDs in this run's run.env; removes temp SAI_ROOT.
# Keeps .cursor/skills/verify-sai/artifacts/. Schema: run.env KEY=value. User: "1. 要 2.要"
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/_common.sh"
load_run_env

ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/../../../.." && pwd)}"

for pid in "${UI_PID:-}" "${RUNTIME_PID:-}"; do
  if pid_alive "$pid"; then
    # Windows: npx/vite often leaves a child node after the recorded PID dies.
    if command -v taskkill >/dev/null 2>&1; then
      taskkill //PID "$pid" //T //F >/dev/null 2>&1 || true
    else
      kill "$pid" 2>/dev/null || true
      sleep 0.5
      if pid_alive "$pid"; then
        kill -9 "$pid" 2>/dev/null || true
      fi
    fi
    echo "stopped pid $pid"
  fi
done

# Last resort: anything still listening on this run's ports (never 8787).
for port in "${VERIFY_UI_PORT:-}" "${VERIFY_RUNTIME_PORT:-}"; do
  [[ -n "$port" && "$port" != "8787" ]] || continue
  if command -v powershell.exe >/dev/null 2>&1; then
    powershell.exe -NoProfile -Command \
      "Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id \$_.OwningProcess -Force -ErrorAction SilentlyContinue }" \
      >/dev/null 2>&1 || true
  fi
done

if [[ -n "${SAI_ROOT:-}" && "$SAI_ROOT" == *sai-verify-* && -d "$SAI_ROOT" ]]; then
  rm -rf "$SAI_ROOT"
  echo "removed $SAI_ROOT"
fi

ART="$ROOT/.cursor/skills/verify-sai/artifacts/${VERIFY_RUN_ID:-}"
if [[ -d "$ART" ]]; then
  echo "artifacts kept at $ART"
fi
echo "cleanup done"
