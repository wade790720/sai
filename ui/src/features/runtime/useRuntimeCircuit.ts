import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  runtimeCognitionJobForRun, runtimeEvents, runtimeRunEvents,
  type CognitionJobStatus, type RuntimeEvent,
} from '../../lib/runtimeApi'
import { stateForEvents } from '../home/phases'
import { primeCognitionJob, useCognitionJob } from '../home/useCognitionJobStatus'
import { projectTrace, type RuntimeTrace } from './runtimeTrace'

type Mode = 'live' | 'replay' | 'restored'
interface Source {
  mode: Mode
  runId: string | null
  events: RuntimeEvent[]
  jobId?: string
  jobStatus?: CognitionJobStatus
  since?: number
  inputChars?: number
  answered?: boolean
  openedAt?: number
  unavailable?: boolean
}

export interface RuntimeCircuitState {
  mode: Mode | null
  trace: RuntimeTrace | null
  openedAt?: number
  replay: () => void
  /** Re-read facts; an unavailable read never changes a recorded job outcome. */
  refresh: () => void
  unavailable: boolean
  expanded: boolean
  setExpanded: (value: boolean) => void
}

/** Same RuntimeEvents + shared CognitionJob source as WORLD-UI-003.
 * SAI-UX-003 only changes disclosure and read ownership, never storage/transport.
 */
export function useRuntimeCircuit() {
  const [source, setSource] = useState<Source | null>(null)
  const [expanded, setExpanded] = useState(false)
  const current = useRef<Source | null>(null)
  // Invalidated synchronously by every send/load/complete/clear. Async reads
  // cannot resurrect an abandoned turn, even before React next renders.
  const generation = useRef(0)
  const commit = useCallback((next: Source | null) => {
    current.current = next
    setSource(next)
  }, [])
  useEffect(() => () => { generation.current++ }, [])

  const { job, status: observedJobStatus, unavailable: jobUnavailable } = useCognitionJob(source?.jobId, source?.jobStatus)
  const trace = useMemo(() => source?.runId ? projectTrace(
    source.runId, source.events,
    source.jobId ? job ?? { status: observedJobStatus ?? source.jobStatus ?? 'UNKNOWN', phases: {} } : null,
    Boolean(source.answered),
  ) : null, [source, job, observedJobStatus])

  const begin = useCallback((inputChars: number) => {
    generation.current++
    commit({ mode: 'live', runId: null, events: [], since: Date.now(), inputChars })
    setExpanded(false)
  }, [commit])

  const tick = useCallback(async (): Promise<string | null> => {
    const src = current.current
    const epoch = generation.current
    if (!src || src.mode !== 'live' || src.answered) return null
    const owns = () => generation.current === epoch && current.current === src
    try {
      let runId = src.runId
      if (!runId) {
        const recent = await runtimeEvents(40)
        if (!owns()) return null
        const req = recent
          .filter((event) => event.event_type === 'core.request.received')
          .filter((event) => Date.parse(event.timestamp) >= (src.since ?? 0) - 1500)
          .filter((event) => src.inputChars === undefined || event.safe_metadata?.input_chars === src.inputChars)
          .sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))[0]
        if (!req) {
          if (src.unavailable) commit({ ...src, unavailable: false })
          return null
        }
        runId = req.run_id
      }
      const events = await runtimeRunEvents(runId)
      if (!owns()) return null
      commit({ ...src, runId, events, unavailable: false })
      return stateForEvents(events)
    } catch {
      if (owns()) commit({ ...src, unavailable: true })
      return null
    }
  }, [commit])

  const complete = useCallback((runId: string, events: RuntimeEvent[] | undefined,
    cognition?: { job_id?: string; status?: CognitionJobStatus }) => {
    generation.current++
    const src = current.current
    if (cognition?.job_id) primeCognitionJob(cognition.job_id, { status: cognition.status })
    commit({
      mode: 'live', runId,
      events: events?.length ? events : src?.runId === runId ? src.events : [],
      jobId: cognition?.job_id, jobStatus: cognition?.status, since: src?.since, answered: true,
    })
  }, [commit])

  const load = useCallback(async (runId: string, mode: 'replay' | 'restored', preserveDisclosure = false) => {
    const epoch = ++generation.current
    // Clear the previous run immediately. A failed read of B must never
    // present A as if it were B's recorded trace.
    const prior = current.current
    const initial: Source = {
      mode, runId, events: prior?.runId === runId ? prior.events : [],
      jobId: prior?.runId === runId ? prior.jobId : undefined,
      jobStatus: prior?.runId === runId ? prior.jobStatus : undefined,
      unavailable: prior?.runId === runId ? prior.unavailable : undefined,
      answered: true, openedAt: Date.now(),
    }
    commit(initial)
    // Refresh replaces facts in the open region. Keep its focused control
    // mounted, and respect a close action made while the read is pending.
    if (!preserveDisclosure) setExpanded(mode === 'replay')
    const [eventRead, jobRead] = await Promise.allSettled([runtimeRunEvents(runId), runtimeCognitionJobForRun(runId)])
    if (generation.current !== epoch || current.current !== initial) return
    const fetchedJob = jobRead.status === 'fulfilled' ? jobRead.value : null
    if (fetchedJob) primeCognitionJob(fetchedJob.id, { job: fetchedJob })
    commit({
      ...initial,
      events: eventRead.status === 'fulfilled' ? eventRead.value : initial.events,
      jobId: fetchedJob?.id ?? initial.jobId, jobStatus: fetchedJob?.status ?? initial.jobStatus,
      unavailable: eventRead.status === 'rejected' || jobRead.status === 'rejected',
    })
  }, [commit])

  const replay = useCallback(() => {
    const runId = current.current?.runId
    if (runId) void load(runId, 'replay')
  }, [load])
  const refresh = useCallback(() => {
    const src = current.current
    if (!src) return
    if (src.mode === 'live' && !src.answered) void tick()
    else if (src.runId) void load(src.runId, src.mode === 'replay' ? 'replay' : 'restored', true)
  }, [load, tick])
  const clear = useCallback(() => {
    generation.current++
    commit(null)
    setExpanded(false)
  }, [commit])

  return {
    state: {
      mode: source?.mode ?? null, trace, openedAt: source?.openedAt,
      replay, refresh, unavailable: Boolean(source?.unavailable || jobUnavailable), expanded, setExpanded,
    } satisfies RuntimeCircuitState,
    begin, tick, complete, load, clear,
  }
}
