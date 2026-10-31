#!/usr/bin/env bash
# Shared helpers for verify-sai scripts. Sourced by launch/doctor/cleanup (not by Sai product code).
# Callers: scripts/doctor.sh, scripts/cleanup.sh, scripts/drive-home-ask.mjs (via env only).
# Data: reads KEY=value run.env (VERIFY_RUN_ID, SAI_ROOT, RUNTIME_PID, UI_PID, ports, STARTED_AT ISO-8601).
# User instruction: "1. 要 2.要"
set -euo pipefail

resolve_run_env() {
  if [[ -n "${VERIFY_RUN_ENV:-}" && -f "$VERIFY_RUN_ENV" ]]; then
    echo "$VERIFY_RUN_ENV"
    return
  fi
  if [[ -z "${VERIFY_RUN_ID:-}" ]]; then
    echo "VERIFY_RUN_ID or VERIFY_RUN_ENV is required" >&2
    return 1
  fi
  local tmp="${TEMP:-${TMPDIR:-/tmp}}"
  local candidate="$tmp/sai-verify-$VERIFY_RUN_ID/.verify/run.env"
  if [[ ! -f "$candidate" ]]; then
    echo "run.env not found: $candidate" >&2
    return 1
  fi
  echo "$candidate"
}

load_run_env() {
  local envf
  envf="$(resolve_run_env)"
  set -a
  # shellcheck disable=SC1090
  source "$envf"
  set +a
  export VERIFY_RUN_ENV="$envf"
}

pid_alive() {
  local pid="$1"
  [[ -n "$pid" ]] || return 1
  kill -0 "$pid" 2>/dev/null
}
