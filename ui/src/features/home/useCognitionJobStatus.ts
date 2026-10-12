import { useCallback, useSyncExternalStore } from 'react'
import { runtimeCognitionJob, type CognitionJobStatus, type CognitionJobSummary } from '../../lib/runtimeApi'

const POLL_INTERVAL_MS = 2500

/**
 * WORLD-001E.2 — quiet polling for one turn's background cognition job.
 * No websocket: /v1/chat already tells the UI the job_id and its initial
 * status (PENDING); this re-fetches GET /v1/cognition/jobs/{id} every few
 * seconds until it reaches a terminal state, then stops. Never blocks input,
 * never shows a percentage.
 *
 * WORLD-UI-003: one shared poller per job. The message that owns the turn
 * and Home's runtime circuit both watch the same job, so they share one poll
 * loop (and one answer) instead of each running their own. A loop runs only
 * while someone is watching and stops at SUCCEEDED/FAILED.
 */

interface Snap {
  job?: CognitionJobSummary
  status?: CognitionJobStatus
  /** Transport observation only; never a replacement job status. */
  unavailable?: boolean
}

interface Entry {
  snap: Snap
  listeners: Set<() => void>
  timer?: ReturnType<typeof setTimeout>
}

const entries = new Map<string, Entry>()
const EMPTY: Snap = {}

const terminal = (s?: CognitionJobStatus) => s === 'SUCCEEDED' || s === 'FAILED'

function entryFor(jobId: string): Entry {
  let e = entries.get(jobId)
  if (!e) {
    e = { snap: {}, listeners: new Set() }
    entries.set(jobId, e)
  }
  return e
}

function publish(e: Entry, snap: Snap) {
  e.snap = snap
  e.listeners.forEach((fn) => fn())
}

function schedule(jobId: string, delay = POLL_INTERVAL_MS) {
  const e = entries.get(jobId)
  if (!e || e.timer || e.listeners.size === 0) return
  // Terminal and already fetched once: nothing left to learn.
  if (terminal(e.snap.status) && e.snap.job) return
  e.timer = setTimeout(async () => {
    e.timer = undefined
    try {
      const job = await runtimeCognitionJob(jobId)
      publish(e, { job, status: job.status })
    } catch {
      // A transient fetch failure (e.g. the runtime restarted mid-poll) is
      // not itself a job failure — retain facts, disclose the failed read.
      if (!e.snap.unavailable) publish(e, { ...e.snap, unavailable: true })
    }
    schedule(jobId)
  }, delay)
}

function subscribe(jobId: string, fn: () => void): () => void {
  const e = entryFor(jobId)
  e.listeners.add(fn)
  schedule(jobId, e.snap.job ? POLL_INTERVAL_MS : 0)
  return () => {
    e.listeners.delete(fn)
    if (e.listeners.size === 0 && e.timer) {
      clearTimeout(e.timer)
      e.timer = undefined
    }
  }
}

/** Seed what is already known (the chat response's status, or a job fetched
 *  by run_id) so watchers render it before the first poll lands. */
export function primeCognitionJob(jobId: string, known: { status?: CognitionJobStatus; job?: CognitionJobSummary }) {
  const e = entryFor(jobId)
  if (known.job) publish(e, { job: known.job, status: known.job.status })
  else if (!e.snap.status && known.status) publish(e, { ...e.snap, status: known.status })
}

/** The whole job summary (phases, counts, timings) for one turn. */
export function useCognitionJob(jobId: string | undefined, initialStatus?: CognitionJobStatus): Snap {
  const sub = useCallback((fn: () => void) => (jobId ? subscribe(jobId, fn) : () => {}), [jobId])
  const get = useCallback(() => (jobId ? entryFor(jobId).snap : EMPTY), [jobId])
  const snap = useSyncExternalStore(sub, get, get)
  // Until the first poll lands, the chat response's own status stands in.
  return snap.status || !initialStatus ? snap : { ...snap, status: initialStatus }
}

export function useCognitionJobStatus(
  jobId: string | undefined,
  initialStatus: CognitionJobStatus | undefined,
): CognitionJobStatus | undefined {
  return useCognitionJob(jobId, initialStatus).status ?? initialStatus
}
