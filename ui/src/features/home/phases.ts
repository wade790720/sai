/** Real backend RuntimeState values, grouped into the phases we surface. */
export const PHASES = [
  { key: 'understanding', states: ['RECEIVING', 'UNDERSTANDING'] },
  { key: 'routing', states: ['ROUTING'] },
  { key: 'model', states: ['WAITING_MODEL'] },
  { key: 'relating', states: ['RELATING'] },
  { key: 'responding', states: ['RESPONDING', 'COMPLETED', 'DEGRADED'] },
] as const

export function phaseIndexFor(runtimeState: string | null): number {
  // UI-only sentinels: -2 is an observed terminal failure, -1 is unknown.
  // Neither is a fabricated return to the Understanding phase.
  if (runtimeState === 'ERROR') return -2
  if (!runtimeState) return -1
  const idx = PHASES.findIndex((p) => (p.states as readonly string[]).includes(runtimeState))
  return idx < 0 ? -1 : idx
}

/** Mirror of sai/runtime/events.py EVENT_TO_STATE (single truth direction:
 *  events -> views). WORLD-UI-003 drives the phases from the run's own
 *  events: /v1/status probes every provider over HTTP and takes seconds,
 *  so its answer usually arrived after the turn it was meant to describe. */
const EVENT_TO_STATE: Record<string, string> = {
  'core.request.received': 'RECEIVING',
  'core.context.assembled': 'UNDERSTANDING',
  'core.capability.selected': 'UNDERSTANDING',
  'model.routing.started': 'ROUTING',
  'model.provider.selected': 'ROUTING',
  'model.request.started': 'WAITING_MODEL',
  'model.request.completed': 'WAITING_MODEL',
  'model.request.failed': 'WAITING_MODEL',
  'librarian.started': 'RELATING',
  'librarian.completed': 'RELATING',
  'core.response.started': 'RESPONDING',
  'core.response.completed': 'RESPONDING',
  'core.run.degraded': 'DEGRADED',
  'core.run.failed': 'ERROR',
  'core.run.completed': 'COMPLETED',
  'source.read.started': 'UNDERSTANDING',
  'source.read.completed': 'UNDERSTANDING',
  'source.read.failed': 'UNDERSTANDING',
  'source.extract.started': 'UNDERSTANDING',
  'source.extract.completed': 'UNDERSTANDING',
  'source.extract.failed': 'UNDERSTANDING',
  'image.extract.started': 'UNDERSTANDING',
  'image.extract.completed': 'UNDERSTANDING',
  'image.extract.failed': 'UNDERSTANDING',
}

export function stateForEvents(events: readonly { event_type: string; sequence: number }[]): string | null {
  let last: { event_type: string; sequence: number } | undefined
  for (const e of events) if (EVENT_TO_STATE[e.event_type] && (!last || e.sequence > last.sequence)) last = e
  return last ? EVENT_TO_STATE[last.event_type] : null
}
