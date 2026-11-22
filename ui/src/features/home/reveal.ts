export const REVEAL_CHARS_PER_SEC = 60
export const REVEAL_MAX_MS = 3000
export const REVEAL_TICK_MS = 33

export function revealDuration(length: number) {
  return Math.min(REVEAL_MAX_MS, (length / REVEAL_CHARS_PER_SEC) * 1000)
}

export function prefersReducedMotion() {
  if (typeof document !== 'undefined' && document.querySelector('.v84r.rm')) return true
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
}

interface Running { id: string; length: number; start: number; duration: number }

export interface Reveal {
  /** Begin revealing message `id` of `length` characters. Reduced motion: nothing runs. */
  start(id: string, length: number): void
  finish(): void
  active(): boolean
  /** Characters of `id` to show, or null when `id` shows in full. */
  shown(id: string): number | null
  subscribe(listener: () => void): () => void
}

export function createReveal(now: () => number = () => performance.now()): Reveal {
  let run: Running | null = null
  let timer: ReturnType<typeof setInterval> | null = null
  let shownCount = 0
  const listeners = new Set<() => void>()
  const emit = () => listeners.forEach((l) => l())

  const stop = () => {
    if (timer !== null) clearInterval(timer)
    timer = null
    run = null
  }
  const tick = () => {
    if (!run) return
    const t = now() - run.start
    if (t >= run.duration) { stop(); emit(); return }
    const next = Math.max(1, Math.floor((run.length * t) / run.duration))
    if (next !== shownCount) { shownCount = next; emit() }
  }

  return {
    start(id, length) {
      stop()
      if (length > 0 && !prefersReducedMotion()) {
        run = { id, length, start: now(), duration: revealDuration(length) }
        shownCount = 1
        timer = setInterval(tick, REVEAL_TICK_MS)
      }
      emit()
    },
    finish() {
      if (!run) return
      stop()
      emit()
    },
    active: () => run !== null,
    shown: (id) => (run && run.id === id ? shownCount : null),
    subscribe(listener) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
  }
}
