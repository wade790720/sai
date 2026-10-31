#!/usr/bin/env bash
# Callers: verify-sai/SKILL.md Doctor section; agents before Drive.
# Reads run.env; GET /v1/status and UI /. No writes. User: "1. 要 2.要"
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/_common.sh"
load_run_env

fail=0
say() { echo "$*"; }
bad() { echo "FAIL: $*" >&2; fail=1; }

say "doctor run_id=${VERIFY_RUN_ID:-?} runtime_port=${VERIFY_RUNTIME_PORT:-?} ui_port=${VERIFY_UI_PORT:-?}"

if [[ "${VERIFY_RUNTIME_PORT:-}" == "8787" ]]; then
  bad "runtime port is 8787 (Owner) — refuse"
fi

if ! pid_alive "${RUNTIME_PID:-}"; then
  bad "RUNTIME_PID ${RUNTIME_PID:-missing} not alive"
else
  say "OK runtime pid $RUNTIME_PID alive"
fi

if ! pid_alive "${UI_PID:-}"; then
  bad "UI_PID ${UI_PID:-missing} not alive"
else
  say "OK ui pid $UI_PID alive"
fi

case "${SAI_ROOT:-}" in
  *sai-verify-*) say "OK SAI_ROOT looks like verify temp: $SAI_ROOT" ;;
  *) bad "SAI_ROOT does not look like sai-verify temp: ${SAI_ROOT:-}" ;;
esac

status="$(curl -sf "http://127.0.0.1:${VERIFY_RUNTIME_PORT}/v1/status" || true)"
if echo "$status" | grep -q '"ok"[[:space:]]*:[[:space:]]*true'; then
  say "OK /v1/status ok=true"
else
  bad "/v1/status not ok: ${status:0:200}"
fi
if echo "$status" | grep -q '"prefer_mock"[[:space:]]*:[[:space:]]*true'; then
  say "OK prefer_mock=true"
else
  bad "prefer_mock is not true (expected --mock launch)"
fi

code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:${VERIFY_UI_PORT}/" || true)"
if [[ "$code" == "200" ]]; then
  say "OK UI HTTP $code"
else
  bad "UI HTTP $code"
fi

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi
echo "doctor PASS"
