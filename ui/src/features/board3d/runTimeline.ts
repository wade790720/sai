/**
 * Runtime events -> ordered board steps. Pure: no clock, no DOM, no React.
 *
 * `SaiCore` emits one ordered sequence per run
 * (request -> context -> capability -> routing -> provider -> response ->
 * terminal). Order and outcome come from the events; the PACE is the board's:
 * event timestamps are whole seconds and a whole run can finish in 600 ms, so
 * played back at real speed most runs would be over before they were seen.
 */

import { PROVIDER_IDS, STORE_IDS } from './boardModel'

export interface RuntimeEventLite {
  event_id: string
  run_id: string
  event_type: string
  timestamp: string
  status?: string
  sequence: number
  safe_metadata?: Record<string, unknown>
}

export type StepPhase = 'enter' | 'ok' | 'fail' | 'end'

export interface StepMeta {
  provider?: string
  model?: string
  latencyMs?: number
  errorCode?: string
  degraded?: boolean
}

export interface Step {
  eventId: string
  runId: string
  eventType: string
  at: string
  chip: string
  phase: StepPhase
  /** Trace a packet travels along on entering `chip`. */
  trace: string | null
  /** Other chips that light with this step (context reading its stores). */
  also: { chip: string; trace: string | null }[]
  /** How long the board dwells on this step before the next one. */
  dwellMs: number
  meta: StepMeta
}

export const TERMINAL_TYPES = new Set(['core.run.completed', 'core.run.failed'])

const KNOWN_PROVIDERS = new Set<string>(PROVIDER_IDS)

const num = (v: unknown): number | undefined =>
  typeof v === 'number' && Number.isFinite(v) ? v : undefined
const str = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined)

export function sortBySequence(events: RuntimeEventLite[]): RuntimeEventLite[] {
  return [...events].sort((a, b) => a.sequence - b.sequence)
}

/** Group a flat feed into runs, each ordered, oldest run first. */
export function groupRuns(events: RuntimeEventLite[]): RuntimeEventLite[][] {
  const by = new Map<string, RuntimeEventLite[]>()
  for (const e of events) {
    const list = by.get(e.run_id)
    if (list) list.push(e)
    else by.set(e.run_id, [e])
  }
  return [...by.values()]
    .map(sortBySequence)
    .sort((a, b) => a[0].timestamp.localeCompare(b[0].timestamp) || a[0].sequence - b[0].sequence)
}

export function isTerminalRun(run: RuntimeEventLite[]): boolean {
  return run.some((e) => TERMINAL_TYPES.has(e.event_type))
}

const providerChip = (name: string | undefined): string | null =>
  name && KNOWN_PROVIDERS.has(name) ? `provider:${name}` : null

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n))

/**
 * @param scale  1 for live playback, 0 to jump straight to the current state
 *               (a run that was already in flight when the page opened).
 */
export function stepsForRun(run: RuntimeEventLite[], scale = 1): Step[] {
  const events = sortBySequence(run)
  const steps: Step[] = []
  // The engine that actually produced the answer decides which bus the
  // response packet arrives on; before any completes, fall back to the last
  // one selected.
  let selected: string | null = null
  let answered: string | null = null
  let degraded = false

  const push = (
    e: RuntimeEventLite,
    chip: string,
    phase: StepPhase,
    trace: string | null,
    dwell: number,
    meta: StepMeta = {},
    also: Step['also'] = [],
  ) =>
    steps.push({
      eventId: e.event_id,
      runId: e.run_id,
      eventType: e.event_type,
      at: e.timestamp,
      chip,
      phase,
      trace,
      also,
      dwellMs: Math.round(dwell * scale),
      meta,
    })

  events.forEach((e, i) => {
    const m = e.safe_metadata ?? {}
    const provider = str(m.provider)
    const pchip = providerChip(provider)
    const meta: StepMeta = {
      provider,
      model: str(m.model),
      latencyMs: num(m.latency_ms),
      errorCode: str(m.error_code),
    }

    switch (e.event_type) {
      case 'core.request.received':
        push(e, 'request', 'enter', 'in>request', 320, meta)
        break
      case 'core.context.assembled':
        push(
          e,
          'context',
          'enter',
          'request>context',
          380,
          meta,
          STORE_IDS.map((s) => ({ chip: `store:${s}`, trace: `store:${s}>context` })),
        )
        break
      // RUNTIME-CHAT-002: only emitted around a real fetch; 003B: or a real
      // attachment extraction in this run (never for a cached snapshot).
      case 'source.read.started':
      case 'source.extract.started':
      case 'image.extract.started':
        push(e, 'read', 'enter', null, 300, meta)
        break
      case 'source.read.completed':
      case 'source.extract.completed':
      case 'image.extract.completed':
        push(e, 'read', 'ok', 'read>context', 300, meta)
        break
      case 'source.read.failed':
      case 'source.extract.failed':
      case 'image.extract.failed':
        push(e, 'read', 'fail', null, 320, meta)
        break
      // LIVING-004D: research stages that really ran; the search chip only for a
      // request actually sent (completed, or failed/abandoned after sending).
      case 'research.started':
      case 'research.evidence.started':
      case 'research.synthesis.started':
        push(e, 'research', 'enter', null, 300, meta)
        break
      case 'research.search.completed':
        push(e, 'search', 'ok', 'search>research', 320, meta)
        break
      case 'research.search.failed':
        push(e, 'search', 'fail', null, 320, meta)
        break
      case 'research.source.acquire.started':
        push(e, 'read', 'enter', null, 300, meta)
        break
      case 'research.source.acquire.completed':
        push(e, 'read', 'ok', 'read>context', 300, meta)
        break
      case 'research.source.acquire.failed':
        push(e, 'read', 'fail', null, 320, meta)
        break
      case 'research.completed':
      case 'research.partial':
        push(e, 'research', 'ok', 'research>context', 320, meta)
        break
      case 'research.cancelled':
      case 'research.timed_out':
      case 'research.failed':
        push(e, 'research', 'fail', null, 320, meta)
        break
      case 'core.capability.selected':
        push(e, 'capability', 'enter', 'context>capability', 300, meta)
        break
      case 'model.routing.started':
        push(e, 'router', 'enter', 'capability>router', 300, meta)
        break
      case 'model.provider.selected':
        selected = pchip ?? selected
        if (pchip) push(e, pchip, 'enter', `router>${pchip}`, 280, meta)
        else push(e, 'router', 'enter', null, 200, meta)
        break
      case 'model.request.started': {
        // Dwell on the engine for about as long as it really took, when a
        // later event in this run says how long that was.
        const end = events
          .slice(i + 1)
          .find(
            (n) =>
              (n.event_type === 'model.request.completed' || n.event_type === 'model.request.failed') &&
              str(n.safe_metadata?.provider) === provider,
          )
        const latency = num(end?.safe_metadata?.latency_ms)
        if (pchip) push(e, pchip, 'enter', null, latency ? clamp(latency * 0.6, 350, 1500) : 600, meta)
        break
      }
      case 'model.request.completed':
        answered = pchip ?? answered
        if (pchip) push(e, pchip, 'ok', null, 260, meta)
        break
      case 'model.request.failed':
        if (pchip) push(e, pchip, 'fail', null, 320, meta)
        break
      case 'core.response.started': {
        const from = answered ?? selected
        push(e, 'response', 'enter', from ? `${from}>response` : null, 300, meta)
        break
      }
      case 'core.response.completed':
        push(e, 'response', 'ok', null, 260, { ...meta, degraded })
        break
      case 'core.run.degraded':
        degraded = true
        push(e, 'response', 'ok', null, 120, { ...meta, degraded: true })
        break
      case 'core.run.completed':
        push(e, 'out', 'end', 'response>out', 500, { ...meta, degraded }, [
          { chip: 'events', trace: 'response>events' },
        ])
        break
      case 'core.run.failed':
        push(e, 'response', 'fail', null, 500, { ...meta, degraded })
        break
      default:
        break
    }
  })

  return steps
}

export interface RunSummary {
  runId: string
  startedAt: string
  endedAt: string | null
  terminal: boolean
  failed: boolean
  degraded: boolean
  provider?: string
  model?: string
  latencyMs?: number
}

export function summarizeRun(run: RuntimeEventLite[]): RunSummary {
  const events = sortBySequence(run)
  const last = events[events.length - 1]
  const done = events.find((e) => e.event_type === 'core.run.completed')
  const failed = events.some((e) => e.event_type === 'core.run.failed')
  const answered = [...events].reverse().find((e) => e.event_type === 'model.request.completed')
  const m = answered?.safe_metadata ?? {}
  return {
    runId: events[0].run_id,
    startedAt: events[0].timestamp,
    endedAt: done || failed ? last.timestamp : null,
    terminal: Boolean(done) || failed,
    failed,
    degraded: events.some((e) => e.event_type === 'core.run.degraded'),
    provider: str(m.provider),
    model: str(m.model),
    latencyMs: num(m.latency_ms),
  }
}
