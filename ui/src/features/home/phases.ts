/** The names of a turn's phases, in order. A turn's phase is an index here, -1 while it is sent and -2 when it failed. */
export const PHASES = [
  { key: 'understanding' },
  { key: 'routing' },
  { key: 'model' },
  { key: 'relating' },
  { key: 'responding' },
] as const
