/** Real backend RuntimeState values, grouped into the phases we surface. */
export const PHASES = [
  { key: 'understanding', states: ['RECEIVING', 'UNDERSTANDING'] },
  { key: 'routing', states: ['ROUTING'] },
  { key: 'model', states: ['WAITING_MODEL'] },
  { key: 'responding', states: ['RESPONDING', 'COMPLETED', 'DEGRADED'] },
] as const

export function phaseIndexFor(runtimeState: string | null): number {
  if (!runtimeState) return 0
  const idx = PHASES.findIndex((p) => (p.states as readonly string[]).includes(runtimeState))
  return idx < 0 ? 0 : idx
}
