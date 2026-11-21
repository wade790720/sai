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
/** Well above one pending listing (the universe list stops at 200). */
const SEEN_PENDING = 500

const KEY = 'sai-orb-seen'

export function readSeen(): Seen {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Seen> | null
    const list = (value: unknown) => Array.isArray(value) ? value.map(String) : []
    if (raw?.v === 1) return { v: 1, letter: String(raw.letter ?? ''), pending: list(raw.pending), jobs: list(raw.jobs) }
  } catch { /* unreadable: nothing counts as seen */ }
  return { v: 1, letter: '', pending: [], jobs: [] }
}

/** Marks `what` as seen on top of what is stored now, never on a tab's own copy, so one tab does not drop the ids
 * another tab saw (R2-B1). Returns what it stored. */
export function writeSeen(what: Parameters<typeof markSeen>[1]): Seen {
  const next = markSeen(readSeen(), what)
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* private mode: the orb asks again next load */ }
  return next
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

/** False when the screen that shows this ending is gone (its source or its conversation was deleted): such an ending
 * can never be seen, so it does not keep the orb on 有新東西. A list is null until it has loaded; then every ending counts.
 * shortcut: `threads` is the conversation list, the latest 50; an ending on an older one counts as gone. Ask the
 * runtime for the one thread if that happens. */
export function canOpen(open: JobEnded['open'], sources: { id: string }[] | null, threads: { id: string }[] | null = null): boolean {
  const among = (list: { id: string }[] | null) => !list || list.some((x) => x.id === open.id)
  if (open.view === 'src') return among(sources)
  if (open.view === 'chats' && open.id) return among(threads)
  return true
}

/** Today's page shows the letter and the pending list, so opening it sees both. The review panel sees the pending list. */
export function markSeen(seen: Seen, what: { letter?: LetterState; pending?: { id: string }[] | null; jobs?: JobEnded[] }): Seen {
  const read = what.letter && typeof what.letter !== 'string' && what.letter.status === 'written' ? what.letter.date : ''
  // A stale tab reading an older letter does not undo a newer one.
  const letter = read > seen.letter ? read : seen.letter
  // Append-only unions in stored order: a stale tab's shorter list drops nothing, and a re-listed id never moves,
  // so two tabs write the same record and stop. Over the cap, only ids no longer listed are dropped, oldest first,
  // so a long-lived item someone already saw is never shown as new again.
  const union = (stored: string[], ids: string[], cap: number) => {
    const all = [...stored, ...ids.filter((id, i) => !stored.includes(id) && ids.indexOf(id) === i)]
    const live = new Set(ids)
    let drop = all.length - cap
    return drop <= 0 ? all : all.filter((id) => live.has(id) || drop-- <= 0)
  }
  const pending = union(seen.pending, (what.pending ?? []).map((p) => p.id), SEEN_PENDING)
  return { v: 1, letter, pending, jobs: union(seen.jobs, (what.jobs ?? []).map((j) => j.id), SEEN_JOBS) }
}
