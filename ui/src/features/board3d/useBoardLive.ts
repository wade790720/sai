import { useEffect, useState, useSyncExternalStore } from 'react'
import {
  runtimeEvents,
  runtimeProviders,
  runtimeSystem,
  type ControlCenter,
  type SystemView,
} from '../../lib/runtimeApi'
import { BoardEngine, type EngineSnapshot } from './boardEngine'

/**
 * Keeps a BoardEngine fed from the runtime.
 *
 * Three independent polls, each at the rate its data actually changes:
 * events (fast while a run is in flight, slow otherwise), system (processes and
 * stores), providers (engine health - no network calls behind it, but it only
 * moves when a route succeeds or fails).
 *
 * A failed poll keeps the last good data on screen. The loopback on some
 * machines drops one connection in a few, and a board that blanks on every
 * dropped poll looks broken when it is not.
 */

export type Connection = 'connecting' | 'ok' | 'down'

const EVENTS_BUSY_MS = 500
const EVENTS_IDLE_MS = 1500
const SYSTEM_MS = 3000
const PROVIDERS_MS = 10_000
const DOWN_AFTER_FAILURES = 3

export interface BoardLive {
  engine: BoardEngine
  snap: EngineSnapshot
  system: SystemView | null
  providers: ControlCenter | null
  connection: Connection
}

export function useBoardLive(): BoardLive {
  const [engine] = useState(() => new BoardEngine())

  const snap = useSyncExternalStore(
    (fn) => engine.subscribe(fn),
    engine.snapshot,
    engine.snapshot,
  )

  const [system, setSystem] = useState<SystemView | null>(null)
  const [providers, setProviders] = useState<ControlCenter | null>(null)
  const [connection, setConnection] = useState<Connection>('connecting')

  // Playback clock. Independent of React and of three.js.
  useEffect(() => {
    let raf = 0
    const loop = () => {
      engine.advance(performance.now())
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [engine])

  // Events: the run pipeline.
  useEffect(() => {
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    let first = true
    let failures = 0

    const tick = async () => {
      if (stop) return
      // Polling pauses while the tab is hidden, but the first poll always
      // runs: a board opened in a background tab must not stay "connecting".
      if (first || !document.hidden) {
        try {
          const events = await runtimeEvents(80)
          if (stop) return
          engine.feed(events, performance.now(), Date.now(), first)
          first = false
          failures = 0
          setConnection('ok')
        } catch {
          failures += 1
          if (failures >= DOWN_AFTER_FAILURES) setConnection('down')
        }
      }
      timer = setTimeout(() => void tick(), engine.busy ? EVENTS_BUSY_MS : EVENTS_IDLE_MS)
    }
    void tick()
    return () => {
      stop = true
      clearTimeout(timer)
    }
  }, [engine])

  // System: processes, stores, and the two things that flash without a run
  // (a loop tick, a growth pass).
  useEffect(() => {
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    let ticks: number | null | undefined
    let growthAt: string | null | undefined
    let firstSystem = true

    const tick = async () => {
      if (stop) return
      if (firstSystem || !document.hidden) {
        firstSystem = false
        try {
          const next = await runtimeSystem()
          if (stop) return
          const now = performance.now()
          if (ticks !== undefined && next.loop.ticks != null && next.loop.ticks !== ticks) {
            engine.flash('loop', now)
          }
          if (growthAt !== undefined && next.growth.last_event_at !== growthAt) {
            engine.flash('growth', now, 'response>growth')
          }
          ticks = next.loop.ticks
          growthAt = next.growth.last_event_at
          setSystem(next)
        } catch {
          // keep the last snapshot
        }
      }
      timer = setTimeout(() => void tick(), SYSTEM_MS)
    }
    void tick()
    return () => {
      stop = true
      clearTimeout(timer)
    }
  }, [engine])

  useEffect(() => {
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    let firstProviders = true
    const tick = async () => {
      if (stop) return
      if (firstProviders || !document.hidden) {
        firstProviders = false
        try {
          const next = await runtimeProviders()
          if (!stop) setProviders(next)
        } catch {
          // keep the last snapshot
        }
      }
      timer = setTimeout(() => void tick(), PROVIDERS_MS)
    }
    void tick()
    return () => {
      stop = true
      clearTimeout(timer)
    }
  }, [])

  return { engine, snap, system, providers, connection }
}
