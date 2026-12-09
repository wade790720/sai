/** Whether the browser can reach the runtime. Provider health is not tracked here. */

export type ConnectionState = 'CONNECTED' | 'DEGRADED' | 'DISCONNECTED' | 'UNKNOWN'

export type RuntimeReachability = {
  connection: ConnectionState
  lastSuccessAt: number | null
  lastFailureAt: number | null
}

const RECENT_MS = 60_000

let snapshot: RuntimeReachability = {
  connection: 'UNKNOWN',
  lastSuccessAt: null,
  lastFailureAt: null,
}

let consecutiveFailures = 0

function setSnapshot(partial: Partial<RuntimeReachability>) {
  snapshot = { ...snapshot, ...partial }
}

export function connectionErrorMessage(): string {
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
  if (recentOk && consecutiveFailures < 3) {
    connection = 'DEGRADED'
  } else if (consecutiveFailures >= 2 || snapshot.lastSuccessAt == null) {
    connection = 'DISCONNECTED'
  } else {
    connection = 'DEGRADED'
  }

  setSnapshot({ connection, lastFailureAt: now })
}
