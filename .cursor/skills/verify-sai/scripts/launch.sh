#!/usr/bin/env bash
# Caller: verify-sai/SKILL.md Launch. Starts isolated runtime+Vite; writes run.env.
# API touched: GET /v1/status (readiness). Ports default 8799/5199; never 8787.
# User instruction: "1. 要 2.要"
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
cd "$ROOT"

VERIFY_RUN_ID="${VERIFY_RUN_ID:-$(date +%Y%m%d-%H%M%S)-$$}"
VERIFY_RUNTIME_PORT="${VERIFY_RUNTIME_PORT:-8799}"
VERIFY_UI_PORT="${VERIFY_UI_PORT:-5199}"
TMP_BASE="${TEMP:-${TMPDIR:-/tmp}}"
SAI_ROOT="${SAI_ROOT:-$TMP_BASE/sai-verify-$VERIFY_RUN_ID}"

if [[ "$VERIFY_RUNTIME_PORT" == "8787" ]]; then
  echo "REFUSE: VERIFY_RUNTIME_PORT must not be 8787 (Owner runtime)" >&2
  exit 2
fi

mkdir -p "$SAI_ROOT/.verify" "$ROOT/.cursor/skills/verify-sai/artifacts/$VERIFY_RUN_ID"
LOG_DIR="$SAI_ROOT/.verify"
UI_ORIGIN="http://127.0.0.1:$VERIFY_UI_PORT"

export SAI_ROOT
export SAI_REQUIRE_ISOLATED_ROOT=1
export SAI_ALLOWED_ORIGINS="$UI_ORIGIN,http://localhost:$VERIFY_UI_PORT"
export PYTHONUNBUFFERED=1
export PYTHONPATH="${ROOT}${PYTHONPATH:+:$PYTHONPATH}"

python -m sai.runtime.server --host 127.0.0.1 --port "$VERIFY_RUNTIME_PORT" --mock \
  >"$LOG_DIR/runtime.log" 2>&1 &
RUNTIME_PID=$!

ready=0
for _ in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:$VERIFY_RUNTIME_PORT/v1/status" | grep -q '"ok"[[:space:]]*:[[:space:]]*true'; then
    ready=1
    break
  fi
  if ! kill -0 "$RUNTIME_PID" 2>/dev/null; then
    echo "Runtime exited early. Tail of log:" >&2
    tail -n 40 "$LOG_DIR/runtime.log" >&2 || true
    exit 1
  fi
  sleep 0.5
done
if [[ "$ready" != "1" ]]; then
  echo "Runtime did not become ready on :$VERIFY_RUNTIME_PORT" >&2
  kill "$RUNTIME_PID" 2>/dev/null || true
  exit 1
fi

(
  cd "$ROOT/ui"
  export VITE_SAI_API="http://127.0.0.1:$VERIFY_RUNTIME_PORT"
  unset SAI_AUTOSTART || true
  npx --yes vite --host 127.0.0.1 --port "$VERIFY_UI_PORT" --strictPort
) >"$LOG_DIR/ui.log" 2>&1 &
UI_PID=$!

ui_ready=0
for _ in $(seq 1 60); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$VERIFY_UI_PORT/" || true)"
  if [[ "$code" == "200" ]]; then
    ui_ready=1
    break
  fi
  if ! kill -0 "$UI_PID" 2>/dev/null; then
    echo "Vite exited early. Tail of log:" >&2
    tail -n 40 "$LOG_DIR/ui.log" >&2 || true
    kill "$RUNTIME_PID" 2>/dev/null || true
    exit 1
  fi
  sleep 0.5
done
if [[ "$ui_ready" != "1" ]]; then
  echo "UI did not become ready on :$VERIFY_UI_PORT" >&2
  kill "$UI_PID" "$RUNTIME_PID" 2>/dev/null || true
  exit 1
fi

RUN_ENV="$SAI_ROOT/.verify/run.env"
cat >"$RUN_ENV" <<EOF
VERIFY_RUN_ID=$VERIFY_RUN_ID
SAI_ROOT=$SAI_ROOT
VERIFY_RUNTIME_PORT=$VERIFY_RUNTIME_PORT
VERIFY_UI_PORT=$VERIFY_UI_PORT
RUNTIME_PID=$RUNTIME_PID
UI_PID=$UI_PID
REPO_ROOT=$ROOT
STARTED_AT=$(date -Iseconds 2>/dev/null || date +%Y-%m-%dT%H:%M:%S%z)
EOF

echo "$RUN_ENV" >"$ROOT/.cursor/skills/verify-sai/artifacts/$VERIFY_RUN_ID/run.env.path"
export VERIFY_RUN_ENV="$RUN_ENV"
export VERIFY_RUN_ID

echo "verify-sai launched"
echo "  RUN_ID=$VERIFY_RUN_ID"
echo "  SAI_ROOT=$SAI_ROOT"
echo "  runtime=http://127.0.0.1:$VERIFY_RUNTIME_PORT  pid=$RUNTIME_PID"
echo "  ui=http://127.0.0.1:$VERIFY_UI_PORT  pid=$UI_PID"
echo "  run.env=$RUN_ENV"
echo "export VERIFY_RUN_ID=$VERIFY_RUN_ID"
echo "export VERIFY_RUN_ENV=$RUN_ENV"
