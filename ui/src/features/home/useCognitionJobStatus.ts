import { useCallback, useSyncExternalStore } from 'react'
import { runtimeCognitionJob, RuntimeHttpError, type CognitionJobStatus } from '../../lib/runtimeApi'

const POLL_INTERVAL_MS = 2500
const MAX_INTERVAL_MS = 60_000

/**
 * WORLD-001E.2: polling, no websocket, because /v1/chat already returns the
 * job_id and its PENDING status.
 * What was read is kept per job, so a message shown again starts from it.
 */

interface Entry {
  status?: CognitionJobStatus | 'GONE'
  failures: number
  listeners: Set<() => void>
  timer?: ReturnType<typeof setTimeout>
}

const entries = new Map<string, Entry>()

const terminal = (s?: CognitionJobStatus | 'GONE') => s === 'SUCCEEDED' || s === 'FAILED' || s === 'GONE'

function entryFor(jobId: string): Entry {
  let e = entries.get(jobId)
  if (!e) {
    e = { failures: 0, listeners: new Set() }
    entries.set(jobId, e)
  }
  return e
}

function schedule(jobId: string, delay = POLL_INTERVAL_MS) {
  const e = entries.get(jobId)
  if (!e || e.timer || e.listeners.size === 0) return
  if (terminal(e.status)) return
  e.timer = setTimeout(async () => {
    e.timer = undefined
    try {
      e.status = (await runtimeCognitionJob(jobId)).status
      e.failures = 0
    } catch (err) {
      if (err instanceof RuntimeHttpError && err.status === 404) e.status = 'GONE'
      else e.failures += 1
    }
    e.listeners.forEach((fn) => fn())
    schedule(jobId, Math.min(POLL_INTERVAL_MS * 2 ** e.failures, MAX_INTERVAL_MS))
  }, delay)
}

function subscribe(jobId: string, fn: () => void): () => void {
  const e = entryFor(jobId)
  e.listeners.add(fn)
  schedule(jobId, e.status ? POLL_INTERVAL_MS : 0)
  return () => {
    e.listeners.delete(fn)
    if (e.listeners.size === 0 && e.timer) {
      clearTimeout(e.timer)
      e.timer = undefined
    }
  }
}

export function useCognitionJobStatus(
  jobId: string | undefined,
  initialStatus: CognitionJobStatus | undefined,
): CognitionJobStatus | undefined {
  const sub = useCallback((fn: () => void) => (jobId ? subscribe(jobId, fn) : () => {}), [jobId])
  const get = useCallback(() => (jobId ? entryFor(jobId).status : undefined), [jobId])
  const read = useSyncExternalStore(sub, get, get)
  // A job the runtime no longer has cannot still be pending.
  if (read === 'GONE') return terminal(initialStatus) ? initialStatus : undefined
  return read ?? initialStatus
}
