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
  /** Background jobs that ended and whose screen has not been open since, oldest first. */
  jobs: JobEnded[]
}

/**
 * A running turn wins over anything new: think until the runtime reports the answer is being written, then answer.
 * The answer stays while the chat reveals its text, and ends when the last character shows.
 */
export function orbState(turn: { reasoning: boolean; phase: number; revealing: boolean }, unseen: Unseen): OrbState {
  if (turn.revealing) return 'answer'
  if (turn.reasoning && turn.phase !== -2) return turn.phase === RESPONDING ? 'answer' : 'think'
  return unseen.letter || unseen.jobs.length > 0 ? 'new' : 'idle'
}

/** The line under the sidebar orb: the i18n key under `orb.` and its values. */
export function orbLine(state: OrbState, unseen: Unseen): [string, Record<string, unknown>?] {
  if (state !== 'new') return [state]
  const job = unseen.jobs.at(-1)
  if (job) return [`job.${job.job}.${job.result}`]
  return ['newLetter']
}

/** The region whose handbook a job ended on, from the key of the run's target; null for a set of picked sources. */
const handbookRegion = (open: JobEnded['open']): string | null =>
  open.view === 'handbook' && open.id?.startsWith('region:') ? open.id.slice('region:'.length) : null

/** The route the orb line opens when it names a job ending, or null when the line is plain text. */
export function orbGo(state: OrbState, unseen: Unseen): string | null {
  const open = state === 'new' ? unseen.jobs.at(-1)?.open : undefined
  if (open?.view === 'reorg' || open?.view === 'lib') return `doc:${open.view}`
  if (open?.view === 'src' && open.id) return `src:${encodeURIComponent(open.id)}`
  const region = open && handbookRegion(open)
  if (region) return `shelf:${encodeURIComponent(region)}`
  if (open?.view === 'chats') return open.id ? `chat:${open.id}` : 'doc:chats'
  return null
}

/** What has been seen: the date of the last letter read, the pending ids already listed and the job endings looked at. */
export interface Seen { v: 1; letter: string; pending: string[]; jobs: string[] }

const SEEN_JOBS = 50

const KEY = 'sai-orb-seen'

export function readSeen(): Seen {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Seen> | null
    const list = (value: unknown) => Array.isArray(value) ? value.map(String) : []
    if (raw?.v === 1) return { v: 1, letter: String(raw.letter ?? ''), pending: list(raw.pending), jobs: list(raw.jobs) }
  } catch {}
  return { v: 1, letter: '', pending: [], jobs: [] }
}

/** Marks `what` as seen on top of what is stored now, never on a tab's own copy, so one tab does not drop the ids
 * another tab saw (R2-B1). Returns what it stored. */
export function writeSeen(what: Parameters<typeof markSeen>[1]): Seen {
  const next = markSeen(readSeen(), what)
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch {}
  return next
}

export function unseenOf(letter: LetterState, seen: Seen, jobs: JobEnded[] = []): Unseen {
  const looked = new Set(seen.jobs)
  return {
    letter: typeof letter !== 'string' && letter.status === 'written' && letter.date !== seen.letter,
    jobs: jobs.filter((j) => !looked.has(j.id)),
  }
}

/** Where the person is: the page the engine shows, the Library source or region open on it, the chat thread open. */
export interface Place { page: string | null; source: string | null; region: string | null; thread: string | null }

/** True when the screen that shows this job's result is the one on screen. */
export function onJobScreen(open: JobEnded['open'], at: Place): boolean {
  if (open.view === 'handbook') return at.page === 'shelf' && at.region !== null && handbookRegion(open) === at.region
  if (open.view !== at.page) return false
  if (open.view === 'src') return open.id === at.source
  if (open.view === 'chats') return !open.id || open.id === at.thread
  return true
}

/** False when the screen that shows this ending has nothing of it left: its source or its conversation was deleted, a
 * handbook's region has no source left, or an organise run's proposals were all decided. Such an ending can never be seen, so it does not keep the orb on
 * 有新東西. A list is null until it has loaded; then every ending counts. `proposals` is passed only for a run that
 * ended done, so a failed run still shows.
 * shortcut: `threads` is the conversation list, the latest 50; an ending on an older one counts as gone. Ask the
 * runtime for the one thread if that happens. */
export function canOpen(
  open: JobEnded['open'], sources: { id: string; primary_region?: { id: string } | null }[] | null, threads: { id: string }[] | null = null, proposals: unknown[] | null = null,
): boolean {
  const among = (list: { id: string }[] | null) => !list || list.some((x) => x.id === open.id)
  if (open.view === 'src') return among(sources)
  if (open.view === 'handbook') return handbookRegion(open) !== null && (!sources || sources.some((s) => s.primary_region?.id === handbookRegion(open)))
  if (open.view === 'chats' && open.id) return among(threads)
  if (open.view === 'reorg') return !proposals || proposals.length > 0
  return true
}

/** Today's page shows the letter, so opening it marks the letter seen. */
export function markSeen(seen: Seen, what: { letter?: LetterState; jobs?: JobEnded[] }): Seen {
  const read = what.letter && typeof what.letter !== 'string' && what.letter.status === 'written' ? what.letter.date : ''
  const letter = read > seen.letter ? read : seen.letter
  const union = (stored: string[], ids: string[], cap: number) => {
    const all = [...stored, ...ids.filter((id, i) => !stored.includes(id) && ids.indexOf(id) === i)]
    const live = new Set(ids)
    let drop = all.length - cap
    return drop <= 0 ? all : all.filter((id) => live.has(id) || drop-- <= 0)
  }
  return { v: 1, letter, pending: seen.pending, jobs: union(seen.jobs, (what.jobs ?? []).map((j) => j.id), SEEN_JOBS) }
}
