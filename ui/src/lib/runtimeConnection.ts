/**
 * RUNTIME-SETTINGS-002.3: whether the runtime process is up and whether the browser can reach it
 * are separate states. Provider health is not tracked here.
 */

export type ProcessState = 'RUNNING' | 'STOPPED' | 'UNKNOWN'
export type ConnectionState =
  | 'CONNECTED'
  | 'DEGRADED'
  | 'DISCONNECTED'
  | 'UNKNOWN'
  | 'RECONNECTING'

export type RuntimeReachability = {
  process: ProcessState
  connection: ConnectionState
  lastSuccessAt: number | null
  lastFailureAt: number | null
}

const RECENT_MS = 60_000

let snapshot: RuntimeReachability = {
  process: 'UNKNOWN',
  connection: 'UNKNOWN',
  lastSuccessAt: null,
  lastFailureAt: null,
}

let consecutiveFailures = 0

function setSnapshot(partial: Partial<RuntimeReachability>) {
  snapshot = { ...snapshot, ...partial }
}

export function getRuntimeReachability(): RuntimeReachability {
  return snapshot
}

export function connectionErrorMessage(
  reach: RuntimeReachability = snapshot,
): string {
  if (
    reach.process === 'RUNNING' &&
    (reach.connection === 'DISCONNECTED' ||
      reach.connection === 'DEGRADED' ||
      reach.connection === 'RECONNECTING' ||
      reach.connection === 'UNKNOWN')
  ) {
    return 'Sai 正在執行，但這個頁面連不上它。請重新整理頁面。'
  }
  return '連不上 Sai。請確認 Sai 已啟動，再試一次。'
}

export function noteRuntimeReachable() {
  consecutiveFailures = 0
  setSnapshot({
    connection: 'CONNECTED',
    lastSuccessAt: Date.now(),
  })
}

export function noteRuntimeUnreachable() {
  const now = Date.now()
  consecutiveFailures += 1
  const recentOk =
    snapshot.lastSuccessAt != null && now - snapshot.lastSuccessAt < RECENT_MS

  let connection: ConnectionState
  if (snapshot.connection === 'RECONNECTING') {
    connection = consecutiveFailures >= 2 ? 'DISCONNECTED' : 'RECONNECTING'
  } else if (recentOk && consecutiveFailures < 3) {
    connection = 'DEGRADED'
  } else if (consecutiveFailures >= 2 || snapshot.lastSuccessAt == null) {
    connection = 'DISCONNECTED'
  } else {
    connection = 'DEGRADED'
  }

  setSnapshot({ connection, lastFailureAt: now })
}
