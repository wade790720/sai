/**
 * Playback state for the board. Plain TypeScript, no React or three.js, so the
 * 3D scene can read it every frame without re-rendering anything and so it can
 * be exercised with a fake clock.
 *
 * The engine only knows "which chips are in which phase right now". What the
 * board LOOKS like for a phase is BoardCanvas's job.
 */

import {
  groupRuns,
  isTerminalRun,
  stepsForRun,
  summarizeRun,
  type RunSummary,
  type RuntimeEventLite,
  type Step,
  type StepMeta,
} from './runTimeline'

export type ChipPhase = 'idle' | 'active' | 'done' | 'failed' | 'degraded'
export type EngineMode = 'idle' | 'live' | 'replay'

interface ChipRt {
  phase: ChipPhase
  since: number
  meta?: StepMeta
}

interface Pulse {
  trace: string
  start: number
  fail: boolean
}

export interface CurrentStep {
  runId: string
  chip: string
  phase: Step['phase']
  eventType: string
  meta: StepMeta
}

export interface EngineSnapshot {
  mode: EngineMode
  current: CurrentStep | null
  lastRun: RunSummary | null
  phases: Record<string, ChipPhase>
  queued: number
}

/** A packet takes this long to cross a trace. */
export const PULSE_MS = 520
/** How long a trace keeps a fading glow after the packet has arrived. */
const TRACE_AFTERGLOW_MS = 700
/** A finished chip glows for this long, then fades to nothing over the same. */
const DONE_FADE_MS = 5000
const DONE_IDLE_MS = 12000
const FLASH_MS = 900
/** A run with no terminal event this old is abandoned, not in flight. */
const STALE_RUN_MS = 60_000

export class BoardEngine {
  private chips = new Map<string, ChipRt>()
  private flashes = new Map<string, number>()
  private pulses: Pulse[] = []
  private queue: Step[] = []
  private enqueued = new Set<string>()
  private nextAt = 0
  private frontier: string | null = null
  private current: CurrentStep | null = null
  private mode: EngineMode = 'idle'
  private replaying = false
  private lastRun: RunSummary | null = null
  private lastRunEvents: RuntimeEventLite[] = []
  private listeners = new Set<() => void>()
  private cached: EngineSnapshot | null = null

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }

  /** Stable between changes, so it is safe as a useSyncExternalStore snapshot. */
  snapshot = (): EngineSnapshot => {
    if (!this.cached) {
      const phases: Record<string, ChipPhase> = {}
      for (const [id, rt] of this.chips) phases[id] = rt.phase
      this.cached = {
        mode: this.mode,
        current: this.current,
        lastRun: this.lastRun,
        phases,
        queued: this.queue.length,
      }
    }
    return this.cached
  }

  private changed() {
    this.cached = null
    for (const fn of this.listeners) fn()
  }

  /**
   * Take in a fresh poll of the event feed.
   *
   * `initial` is the first poll after the page opens. History is not replayed
   * then - a board that wakes up by re-running the last hour is noise - except
   * for a run that is genuinely still in flight.
   */
  feed(events: RuntimeEventLite[], now: number, wallNow: number, initial = false): void {
    const runs = groupRuns(events)
    if (!runs.length) return
    let dirty = false

    if (initial) {
      for (const run of runs) for (const e of run) this.enqueued.add(e.event_id)
      const latest = runs[runs.length - 1]
      this.setLast(latest)
      const started = Date.parse(latest[0].timestamp)
      const fresh = Number.isFinite(started) && wallNow - started < STALE_RUN_MS
      if (!isTerminalRun(latest) && fresh) {
        // Already running when the page opened: catch up instantly, then
        // follow along.
        this.queue.push(...stepsForRun(latest, 0))
        this.nextAt = now
      }
      this.changed()
      return
    }

    for (const run of runs) {
      const fresh = stepsForRun(run).filter((s) => !this.enqueued.has(s.eventId))
      for (const e of run) {
        if (!this.enqueued.has(e.event_id)) {
          this.enqueued.add(e.event_id)
          dirty = true
        }
      }
      if (fresh.length) this.queue.push(...fresh)
    }
    this.setLast(runs[runs.length - 1])
    if (dirty) this.changed()
  }

  private setLast(run: RuntimeEventLite[]) {
    this.lastRunEvents = run
    this.lastRun = summarizeRun(run)
  }

  /** Play the most recent run again from its events. */
  replay(now: number): boolean {
    if (!this.lastRunEvents.length) return false
    this.reset()
    this.queue = stepsForRun(this.lastRunEvents)
    this.nextAt = now
    this.replaying = true
    this.changed()
    return true
  }

  /** Light one chip briefly with no run behind it (a loop tick, a growth pass). */
  flash(chip: string, now: number, trace: string | null = null): void {
    this.flashes.set(chip, now)
    if (trace) this.pulses.push({ trace, start: now, fail: false })
    this.changed()
  }

  private reset() {
    this.chips.clear()
    this.frontier = null
    this.current = null
    this.queue = []
  }

  private set(chip: string, phase: ChipPhase, now: number, meta?: StepMeta) {
    this.chips.set(chip, { phase, since: now, meta })
  }

  private apply(step: Step, now: number) {
    if (step.eventType === 'core.request.received') {
      // A new run: the previous one's leftovers must not read as this one's.
      this.chips.clear()
      this.frontier = null
    }

    const { chip, phase, meta } = step
    if (phase === 'enter') {
      const prev = this.frontier ? this.chips.get(this.frontier) : undefined
      if (this.frontier && this.frontier !== chip && prev?.phase === 'active') {
        this.set(this.frontier, 'done', now, prev.meta)
      }
      this.set(chip, 'active', now, meta)
      this.frontier = chip
    } else if (phase === 'ok') {
      this.set(chip, meta.degraded ? 'degraded' : 'done', now, meta)
    } else if (phase === 'fail') {
      this.set(chip, 'failed', now, meta)
    } else {
      // Terminal: nothing is in flight any more.
      for (const [id, rt] of this.chips) {
        if (rt.phase === 'active') this.set(id, 'done', now, rt.meta)
      }
      this.set(chip, 'done', now, meta)
      this.frontier = null
    }

    if (step.trace) this.pulses.push({ trace: step.trace, start: now, fail: phase === 'fail' })
    for (const o of step.also) {
      this.flashes.set(o.chip, now)
      if (o.trace) this.pulses.push({ trace: o.trace, start: now, fail: false })
    }

    this.current = { runId: step.runId, chip, phase, eventType: step.eventType, meta }
    this.mode = this.replaying ? 'replay' : 'live'
    if (phase === 'end' || step.eventType === 'core.run.failed') {
      this.mode = 'idle'
      this.replaying = false
    }
  }

  /** Advance playback to `now`. True when something the UI shows changed. */
  advance(now: number): boolean {
    let changed = false
    while (this.queue.length && now >= this.nextAt) {
      const step = this.queue.shift()!
      this.apply(step, now)
      // Behind by more than a run's worth: catch up rather than lag.
      const pace = this.queue.length > 10 ? 0.35 : 1
      this.nextAt = now + step.dwellMs * pace
      changed = true
    }

    for (const [id, rt] of this.chips) {
      if (rt.phase === 'done' && now - rt.since > DONE_IDLE_MS) {
        this.chips.delete(id)
        changed = true
      }
    }
    if (this.pulses.length) {
      const keep = this.pulses.filter((p) => now - p.start < PULSE_MS + TRACE_AFTERGLOW_MS + 200)
      if (keep.length !== this.pulses.length) this.pulses = keep
    }
    for (const [id, at] of this.flashes) if (now - at > FLASH_MS * 4) this.flashes.delete(id)

    // An in-flight run whose next event never came must not glow forever.
    if (this.mode !== 'idle' && !this.queue.length && this.frontier) {
      const rt = this.chips.get(this.frontier)
      if (rt && now - rt.since > STALE_RUN_MS) {
        this.set(this.frontier, 'failed', now, rt.meta)
        this.frontier = null
        this.mode = 'idle'
        changed = true
      }
    }

    if (changed) this.changed()
    return changed
  }

  /** What to draw for a chip this frame. `glow` is 0..1. */
  visual(id: string, now: number): { phase: ChipPhase; glow: number } {
    const rt = this.chips.get(id)
    let phase: ChipPhase = 'idle'
    let glow = 0
    if (rt) {
      phase = rt.phase
      const age = now - rt.since
      if (rt.phase === 'active') glow = 0.72 + 0.28 * Math.sin(now / 130)
      else if (rt.phase === 'done') glow = Math.exp(-Math.max(0, age - 900) / (DONE_FADE_MS / 3))
      else glow = 0.6 + 0.1 * Math.sin(now / 320)
    }
    const at = this.flashes.get(id)
    if (at !== undefined) glow = Math.max(glow, Math.exp(-(now - at) / FLASH_MS))
    return { phase, glow }
  }

  /** What the last event that touched this chip said (engine, model, latency, error). */
  metaOf(id: string): StepMeta | undefined {
    return this.chips.get(id)?.meta
  }

  /** 0..1 brightness of a trace: full while a packet crosses, then fading. */
  traceGlow(id: string, now: number): number {
    let level = 0
    for (const p of this.pulses) {
      if (p.trace !== id) continue
      const age = now - p.start
      if (age < 0) continue
      const l = age <= PULSE_MS ? 1 : Math.exp(-(age - PULSE_MS) / (TRACE_AFTERGLOW_MS / 2.2))
      if (l > level) level = l
    }
    return level
  }

  /** Packets in flight: which trace, how far along (0..1). */
  packets(now: number): { trace: string; u: number; fail: boolean }[] {
    const out: { trace: string; u: number; fail: boolean }[] = []
    for (const p of this.pulses) {
      const u = (now - p.start) / PULSE_MS
      if (u >= 0 && u <= 1) out.push({ trace: p.trace, u, fail: p.fail })
    }
    return out
  }

  /** True while the board is playing something or holding a lit chip. */
  get busy(): boolean {
    return this.mode !== 'idle' || this.queue.length > 0
  }

  /** True while anything could still be drawn lit — a run, a lit or fading
   *  chip, a packet/afterglow or a flash. The canvas renders on demand and
   *  only asks for frames while this holds. */
  get lit(): boolean {
    return this.busy || this.chips.size > 0 || this.pulses.length > 0 || this.flashes.size > 0
  }
}
