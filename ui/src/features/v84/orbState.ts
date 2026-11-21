import type { JobEnded } from '../../lib/runtimeApi'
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
  /** Background jobs that ended and whose screen has not been open since, oldest first. */
  jobs: JobEnded[]
}

/**
 * A running turn wins over anything new: think until the runtime reports the answer is being written, then answer.
 * The answer stays while the chat reveals its text, and ends when the last character shows.
 * Phase -2 is an observed failure, so the orb is idle again before the request settles.
 */
export function orbState(turn: { reasoning: boolean; phase: number; revealing: boolean }, unseen: Unseen): OrbState {
  if (turn.revealing) return 'answer'
  if (turn.reasoning && turn.phase !== -2) return turn.phase === RESPONDING ? 'answer' : 'think'
  return unseen.letter || unseen.pending > 0 || unseen.jobs.length > 0 ? 'new' : 'idle'
}

/** The line under the sidebar orb: the i18n key under `orb.` and its values. */
export function orbLine(state: OrbState, unseen: Unseen): [string, Record<string, unknown>?] {
  if (state !== 'new') return [state]
  // The latest ending first: it is what just happened.
  const job = unseen.jobs.at(-1)
  if (job) return [`job.${job.job}.${job.result}`]
  return unseen.letter ? ['newLetter'] : ['newPending', { count: unseen.pending }]
}

/** What has been seen: the date of the last letter read, the pending ids already listed and the job endings looked at. */
export interface Seen { v: 1; letter: string; pending: string[]; jobs: string[] }

/** The runtime replays its latest 20 endings on each connect; this keeps more than that. */
const SEEN_JOBS = 50

const KEY = 'sai-orb-seen'

export function readSeen(): Seen {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Seen> | null
    const list = (value: unknown) => Array.isArray(value) ? value.map(String) : []
    if (raw?.v === 1) return { v: 1, letter: String(raw.letter ?? ''), pending: list(raw.pending), jobs: list(raw.jobs) }
  } catch { /* unreadable: nothing counts as seen */ }
  return { v: 1, letter: '', pending: [], jobs: [] }
}

/** Stores `seen` on top of what any tab stored, so one tab does not drop the ids another tab saw. Returns what it stored. */
export function writeSeen(seen: Seen): Seen {
  const stored = readSeen()
  const jobs = [...stored.jobs, ...seen.jobs.filter((id) => !stored.jobs.includes(id))].slice(-SEEN_JOBS)
  const merged: Seen = { v: 1, letter: stored.letter > seen.letter ? stored.letter : seen.letter, pending: seen.pending, jobs }
  try { localStorage.setItem(KEY, JSON.stringify(merged)) } catch { /* private mode: the orb asks again next load */ }
  return merged
}

export function unseenOf(letter: LetterState, pending: { id: string }[] | null, seen: Seen, jobs: JobEnded[] = []): Unseen {
  const known = new Set(seen.pending)
  const looked = new Set(seen.jobs)
  return {
    letter: typeof letter !== 'string' && letter.status === 'written' && letter.date !== seen.letter,
    pending: (pending ?? []).filter((p) => !known.has(p.id)).length,
    jobs: jobs.filter((j) => !looked.has(j.id)),
  }
}

/** Where the person is: the page the engine shows, the Library source open on it, the chat thread open. */
export interface Place { page: string | null; source: string | null; thread: string | null }

/** True when the screen that shows this job's result is the one on screen. */
export function onJobScreen(open: JobEnded['open'], at: Place): boolean {
  if (open.view !== at.page) return false
  if (open.view === 'src') return open.id === at.source
  if (open.view === 'chats') return !open.id || open.id === at.thread
  return true
}

/** False when the screen that shows this ending is gone (its source was deleted): such an ending can never be seen,
 * so it does not keep the orb on 有新東西. `sources` is null until the Library has loaded; then every ending counts. */
export function canOpen(open: JobEnded['open'], sources: { id: string }[] | null): boolean {
  return open.view !== 'src' || !sources || sources.some((s) => s.id === open.id)
}

/** Today's page shows the letter and the pending list, so opening it sees both. The review panel sees the pending list. */
export function markSeen(seen: Seen, what: { letter?: LetterState; pending?: { id: string }[] | null; jobs?: JobEnded[] }): Seen {
  const letter = what.letter && typeof what.letter !== 'string' && what.letter.status === 'written' ? what.letter.date : seen.letter
  const pending = what.pending ? what.pending.map((p) => p.id) : seen.pending
  const added = (what.jobs ?? []).map((j) => j.id).filter((id) => !seen.jobs.includes(id))
  return { v: 1, letter, pending, jobs: [...seen.jobs, ...added].slice(-SEEN_JOBS) }
}
