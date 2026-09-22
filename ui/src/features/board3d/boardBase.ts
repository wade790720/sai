import type { ControlCenter, SystemView } from '../../lib/runtimeApi'
import type { ChipBase } from './BoardCanvas'
import { CHIPS, PROVIDER_IDS, STORE_IDS } from './boardModel'

/**
 * The board's steady state: which LEDs are green while nothing is running.
 *
 * Every colour here is a claim about the runtime, so each comes from a real
 * source - `/v1/system` for processes and stores, `/v1/providers` for engine
 * health. A source that has not answered yet is drawn as "unknown", not "ok".
 */

const OK = '#6fae8f'
const WARN = '#c9a26a'
const BAD = '#b46a6a'
const OFF = '#3a403f'
const DEV = '#7c93ff'
/** Stage and connector chips have no health of their own. */
const IDLE = '#2f5a55'

export function computeBase(
  system: SystemView | null,
  providers: ControlCenter | null,
  runtimeDown: boolean,
): Record<string, ChipBase> {
  const out: Record<string, ChipBase> = {}
  for (const c of CHIPS) {
    if (c.kind === 'stage' || c.kind === 'io') out[c.id] = { led: IDLE, body: 0.9 }
  }

  out.runtime = system
    ? { led: OK, body: 1 }
    : { led: runtimeDown ? BAD : OFF, body: runtimeDown ? 0.5 : 0.6 }

  const loop = system?.loop.state
  out.loop =
    loop === 'RUNNING'
      ? { led: OK, body: 1 }
      : loop === 'STALE'
        ? { led: WARN, body: 0.65 }
        : { led: OFF, body: 0.45 } // STOPPED, NOT_SEEN, or no answer yet

  const storeChip = (id: string) => (id === 'events' ? 'events' : `store:${id}`)
  for (const id of [...STORE_IDS, 'events']) out[storeChip(id)] = { led: OFF, body: 0.5 }
  for (const s of system?.stores ?? []) {
    out[storeChip(s.id)] =
      s.state === 'OK'
        ? { led: OK, body: 0.9 }
        : s.state === 'DEGRADED'
          ? { led: WARN, body: 0.65 }
          : { led: OFF, body: 0.45 }
  }

  for (const id of PROVIDER_IDS) {
    const chip = `provider:${id}`
    if (id === 'mock') {
      out[chip] = { led: DEV, body: 0.8 } // the development fallback, always present
      continue
    }
    const card = providers?.providers.find((p) => p.id === id)
    if (!card) {
      out[chip] = { led: OFF, body: 0.4 }
    } else if (!card.configured || !card.enabled) {
      out[chip] = { led: OFF, body: 0.35 }
    } else if (card.health === 'AVAILABLE') {
      out[chip] = { led: OK, body: 1 }
    } else if (card.health === 'BLOCKED') {
      out[chip] = { led: BAD, body: 0.4 }
    } else if (card.health === 'DEGRADED') {
      out[chip] = { led: WARN, body: 0.7 }
    } else {
      out[chip] = { led: IDLE, body: 0.8 } // configured, never called yet
    }
  }
  return out
}
