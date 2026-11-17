import { PHASES } from '../home/phases'
import type { LetterState } from './letter'

/** What Sai is doing, shown by every orb at once. */
export type OrbState = 'idle' | 'think' | 'answer' | 'new'

const RESPONDING = PHASES.findIndex((p) => p.key === 'responding')

/** Things the person has not looked at yet. */
export interface Unseen {
  /** Today's letter is written and its page has not been open since. */
  letter: boolean
  /** Knowledge waiting for confirmation that the person has not seen listed. */
  pending: number
}

/**
 * A running turn wins over anything new: think until the runtime reports the answer is being written, then answer.
 * The answer stays while the chat reveals its text, and ends when the last character shows.
 * Phase -2 is an observed failure, so the orb is idle again before the request settles.
 */
export function orbState(turn: { reasoning: boolean; phase: number; revealing: boolean }, unseen: Unseen): OrbState {
  if (turn.revealing) return 'answer'
  if (turn.reasoning && turn.phase !== -2) return turn.phase === RESPONDING ? 'answer' : 'think'
  return unseen.letter || unseen.pending > 0 ? 'new' : 'idle'
}

/** The line under the sidebar orb: the i18n key under `orb.` and its values. */
export function orbLine(state: OrbState, unseen: Unseen): [string, Record<string, unknown>?] {
  if (state !== 'new') return [state]
  return unseen.letter ? ['newLetter'] : ['newPending', { count: unseen.pending }]
}

/** What has been seen: the date of the last letter read and the pending ids already listed. */
export interface Seen { v: 1; letter: string; pending: string[] }

const KEY = 'sai-orb-seen'

export function readSeen(): Seen {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Seen> | null
    if (raw?.v === 1) return { v: 1, letter: String(raw.letter ?? ''), pending: Array.isArray(raw.pending) ? raw.pending.map(String) : [] }
  } catch { /* unreadable: nothing counts as seen */ }
  return { v: 1, letter: '', pending: [] }
}

export function writeSeen(seen: Seen) {
  try { localStorage.setItem(KEY, JSON.stringify(seen)) } catch { /* private mode: the orb asks again next load */ }
}

export function unseenOf(letter: LetterState, pending: { id: string }[] | null, seen: Seen): Unseen {
  const known = new Set(seen.pending)
  return {
    letter: typeof letter !== 'string' && letter.status === 'written' && letter.date !== seen.letter,
    pending: (pending ?? []).filter((p) => !known.has(p.id)).length,
  }
}

/** Today's page shows the letter and the pending list, so opening it sees both. The review panel sees the pending list. */
export function markSeen(seen: Seen, what: { letter?: LetterState; pending?: { id: string }[] | null }): Seen {
  const letter = what.letter && typeof what.letter !== 'string' && what.letter.status === 'written' ? what.letter.date : seen.letter
  const pending = what.pending ? what.pending.map((p) => p.id) : seen.pending
  return { v: 1, letter, pending }
}
