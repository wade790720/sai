import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  runtimeCognitionJobForRun,
  runtimeEvents,
  runtimeRunEvents,
  type CognitionJobStatus,
  type RuntimeEvent,
} from '../../lib/runtimeApi'
import { stateForEvents } from '../home/phases'
import { primeCognitionJob, useCognitionJob } from '../home/useCognitionJobStatus'
import { projectTrace, traceBusy, type RuntimeTrace } from './runtimeTrace'

/**
 * Where Home's runtime circuit gets its facts (WORLD-UI-003). No new
 * transport and no new store:
 *
 *   during the answer  the run is found by its own core.request.received
 *                      event (recent events, sent-time + message length),
 *                      then /v1/events?run_id gives its real events — both
 *                      millisecond reads, polled on Home's existing beat;
 *   at the answer      /v1/chat returns the run's complete event list and
 *                      the background job id;
 *   after the answer   the job is watched through the shared poller
 *                      (useCognitionJob), which stops at a terminal state;
 *   replay / reload    both are re-read by run_id — events and jobs are
 *                      durable, so a past turn replays exactly as recorded.
 */

type Mode = 'live' | 'replay' | 'restored'

interface Source {
  mode: Mode
  runId: string | null
  events: RuntimeEvent[]
  jobId?: string
  jobStatus?: CognitionJobStatus
  /** When the turn was sent and how long it was (live only): a run is
   *  adopted only if its request event matches both. */
  since?: number
  inputChars?: number
  answered?: boolean
  /** When this view was opened: every replay re-grows from here. */
  openedAt?: number
}

export interface RuntimeCircuitState {
  mode: Mode | null
  trace: RuntimeTrace | null
  openedAt?: number
  /** Re-grow this turn's recorded path from the start. */
  replay: () => void
  expanded: boolean
  setExpanded: (v: boolean) => void
}

/** How long a finished live turn stays open before settling into its
 *  summary — unless the viewer opened or touched it (then it stays). */
const SETTLE_MS = 8000

export function useRuntimeCircuit() {
  const [source, setSource] = useState<Source | null>(null)
  const [expanded, setExpandedState] = useState(false)
  // Opened (or handled) by the viewer: stays open until they close it.
  const [pinned, setPinned] = useState(false)
  const setExpanded = useCallback((v: boolean) => {
    setPinned(v)
    setExpandedState(v)
  }, [])
  // Async callbacks read the latest source through this, never a stale closure.
  const current = useRef<Source | null>(null)
  useLayoutEffect(() => {
    current.current = source
  }, [source])

  const { job } = useCognitionJob(source?.jobId, source?.jobStatus)

  const trace = useMemo(
    () => (source?.runId ? projectTrace(source.runId, source.events, source.jobId ? (job ?? { status: source.jobStatus ?? 'PENDING', phases: {} }) : null) : null),
    [source, job],
  )

  /** A new turn was sent: open an empty live circuit. */
  const begin = useCallback((inputChars: number) => {
    setSource({ mode: 'live', runId: null, events: [], since: Date.now(), inputChars })
    setPinned(false)
    setExpandedState(true)
  }, [])

  /**
   * One tick of Home's poll while the answer is pending. Finds this turn's
   * run the moment the runtime records it, then pulls its events. Returns
   * the runtime state those events imply (for the phase indicator), or
   * null while nothing is known yet — never a guess.
   */
  const tick = useCallback(async (): Promise<string | null> => {
    const src = current.current
    if (!src || src.mode !== 'live' || src.answered) return null
    try {
      let runId = src.runId
      if (!runId) {
        const recent = await runtimeEvents(40)
        const req = recent
          .filter((e) => e.event_type === 'core.request.received')
          .filter((e) => Date.parse(e.timestamp) >= (src.since ?? 0) - 1500)
          .filter((e) => src.inputChars === undefined || e.safe_metadata?.input_chars === src.inputChars)
          .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))[0]
        if (!req) return null
        runId = req.run_id
      }
      const events = await runtimeRunEvents(runId)
      setSource((s) => (s === current.current && s && !s.answered ? { ...s, runId, events } : s))
      return stateForEvents(events)
    } catch {
      // Unreachable for a moment: keep what is on screen, never guess.
      return null
    }
  }, [])

  /** The answer came back: the chat response is the complete record. */
  const complete = useCallback(
    (runId: string, events: RuntimeEvent[] | undefined, cognition?: { job_id?: string; status?: CognitionJobStatus }) => {
      if (cognition?.job_id) primeCognitionJob(cognition.job_id, { status: cognition.status })
      setSource((s) => ({
        mode: 'live',
        runId,
        events: events && events.length ? events : (s?.runId === runId ? s.events : []),
        jobId: cognition?.job_id,
        jobStatus: cognition?.status,
        since: s?.since,
        answered: true,
      }))
    },
    [],
  )

  /** Re-read a recorded turn by run_id (replay from a message, or restore
   *  the latest turn after a reload). */
  const load = useCallback(async (runId: string, mode: 'replay' | 'restored') => {
    try {
      const [events, job] = await Promise.all([runtimeRunEvents(runId), runtimeCognitionJobForRun(runId)])
      if (job) primeCognitionJob(job.id, { job })
      setSource({ mode, runId, events, jobId: job?.id, jobStatus: job?.status, answered: true, openedAt: Date.now() })
      const busy = job ? job.status === 'PENDING' || job.status === 'RUNNING' : false
      // A replay opens; a restored turn opens only if it is still working.
      setPinned(mode === 'replay')
      setExpandedState(mode === 'replay' || busy)
    } catch {
      // Nothing recorded to show — leave the circuit as it was.
    }
  }, [])

  const replay = useCallback(() => {
    const runId = current.current?.runId
    if (runId) void load(runId, 'replay')
  }, [load])

  const clear = useCallback(() => {
    setSource(null)
    setPinned(false)
    setExpandedState(false)
  }, [])

  // A live (or reload-restored) turn settles into its summary a moment after
  // everything is done; a replay stays open until it is closed.
  const busy = trace ? traceBusy(trace) : source?.mode === 'live'
  useEffect(() => {
    if (!source || pinned || busy || !expanded) return
    const id = setTimeout(() => setExpandedState(false), SETTLE_MS)
    return () => clearTimeout(id)
  }, [source, busy, expanded, pinned])

  return {
    state: { mode: source?.mode ?? null, trace, openedAt: source?.openedAt, replay, expanded, setExpanded } satisfies RuntimeCircuitState,
    begin,
    tick,
    complete,
    load,
    clear,
  }
}
