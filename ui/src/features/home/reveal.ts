/**
 * The runtime returns a whole answer at once; the chat shows it step by step.
 * This store is the only clock: the chat reads how much text to show, and the
 * orbs read whether a reveal is running. When the text is all shown, the
 * answer state ends in the same tick.
 */

/** Reveal speed: characters per second (about a fast reader). */
export const REVEAL_CHARS_PER_SEC = 60
/** No answer takes longer than this to reveal; a long one reveals faster. */
export const REVEAL_MAX_MS = 3000
/** How often the shown text grows. */
export const REVEAL_TICK_MS = 33

export function revealDuration(length: number) {
  return Math.min(REVEAL_MAX_MS, (length / REVEAL_CHARS_PER_SEC) * 1000)
}

/** The app's own 減少動態 switch sets `.rm` on the workspace root; the OS setting counts too. */
export function prefersReducedMotion() {
  if (typeof document !== 'undefined' && document.querySelector('.v84r.rm')) return true
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
}

interface Running { id: string; length: number; start: number; duration: number }

export interface Reveal {
  /** Begin revealing message `id` of `length` characters. Reduced motion: nothing runs. */
  start(id: string, length: number): void
  /** Show everything now (a click or a key, a new message, another thread). */
  finish(): void
  /** True while text is still appearing. */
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
        // the first frame already shows a character, so no empty bubble appears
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
