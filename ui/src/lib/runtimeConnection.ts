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

const PROCESS_LABEL: Record<ProcessState, string> = {
  RUNNING: '程序執行中',
  STOPPED: '程序已停止',
  UNKNOWN: '無法確認程序狀態',
}

const CONNECTION_LABEL: Record<ConnectionState, string> = {
  CONNECTED: '已連線',
  DEGRADED: '連線不穩定',
  DISCONNECTED: '無法連線',
  UNKNOWN: '尚未確認連線',
  RECONNECTING: '正在重新連線…',
}

const RECENT_MS = 60_000

let snapshot: RuntimeReachability = {
  process: 'UNKNOWN',
  connection: 'UNKNOWN',
  lastSuccessAt: null,
  lastFailureAt: null,
}

let consecutiveFailures = 0
const listeners = new Set<() => void>()

function emit() {
  for (const fn of listeners) fn()
}

function setSnapshot(partial: Partial<RuntimeReachability>) {
  snapshot = { ...snapshot, ...partial }
  emit()
}

export function getRuntimeReachability(): RuntimeReachability {
  return snapshot
}

export function subscribeRuntimeReachability(fn: () => void): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function processLabel(state: ProcessState = snapshot.process): string {
  return PROCESS_LABEL[state]
}

export function connectionLabel(state: ConnectionState = snapshot.connection): string {
  return CONNECTION_LABEL[state]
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

export function setProcessState(process: ProcessState) {
  setSnapshot({ process })
}

export function noteProcessFromDevStatus(runtimeUp: boolean | null) {
  if (runtimeUp === null) setProcessState('UNKNOWN')
  else setProcessState(runtimeUp ? 'RUNNING' : 'STOPPED')
}

export function beginReconnect() {
  consecutiveFailures = 0
  setSnapshot({ connection: 'RECONNECTING' })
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

export function deriveConnectionState(input: {
  consecutiveFailures: number
  lastSuccessAt: number | null
  now: number
  reconnecting?: boolean
}): ConnectionState {
  if (input.reconnecting) {
    return input.consecutiveFailures >= 2 ? 'DISCONNECTED' : 'RECONNECTING'
  }
  const recentOk =
    input.lastSuccessAt != null && input.now - input.lastSuccessAt < RECENT_MS
  if (input.consecutiveFailures === 0 && input.lastSuccessAt != null) return 'CONNECTED'
  if (input.consecutiveFailures === 0) return 'UNKNOWN'
  if (recentOk && input.consecutiveFailures < 3) return 'DEGRADED'
  if (input.consecutiveFailures >= 2 || input.lastSuccessAt == null) return 'DISCONNECTED'
  return 'DEGRADED'
}

export function resetRuntimeReachabilityForTests() {
  consecutiveFailures = 0
  snapshot = {
    process: 'UNKNOWN',
    connection: 'UNKNOWN',
    lastSuccessAt: null,
    lastFailureAt: null,
  }
  emit()
}
