import { RuntimeHttpError, type ActivityDay, type DailyPickSource, type DailySource } from '../../../lib/runtimeApi'

/**
 * Pure Daily Sync rules (SPEC daily_sync, ADR-065). No clock is read here:
 * every function that needs "now" or "today" takes it as an argument.
 */

/** The evening offer starts at this local time (minutes after midnight). */
export const EVENING_REVIEW_AT = 22 * 60 + 30

const pad = (n: number) => String(n).padStart(2, '0')

/** YYYY-MM-DD in the person's local time. */
export const localDate = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

/** A YYYY-MM-DD string as a local midnight. */
export const parseLocal = (s: string) => {
  const [y, m, d] = s.split('-').map(Number)
  return new Date(y, m - 1, d)
}

export const isWeekend = (s: string) => {
  const wd = parseLocal(s).getDay()
  return wd === 0 || wd === 6
}

/** A check-in is a confirmed plan or a written review. Highlights alone are not one. */
export const checkedIn = (d: ActivityDay) => d.plan_confirmed || d.reviewed

/**
 * Current streak, in weekdays. Weekends and REST days never break it and never
 * count. Today not yet done does not break it. `days` is oldest first.
 */
export function currentStreak(days: ActivityDay[], today: string): number {
  let n = 0
  for (let i = days.length - 1; i >= 0; i--) {
    const d = days[i]
    if (d.date > today) continue
    if (isWeekend(d.date) || d.rest) continue
    if (checkedIn(d)) n++
    else if (d.date === today) continue
    else break
  }
  return n
}

/** Longest run under the same rules. */
export function longestStreak(days: ActivityDay[], today: string): number {
  let best = 0
  let run = 0
  for (const d of days) {
    if (d.date > today || isWeekend(d.date) || d.rest) continue
    if (checkedIn(d)) best = Math.max(best, ++run)
    else if (d.date !== today) run = 0
  }
  return best
}

export type DotKind = 'empty' | 'half' | 'full' | 'rest'

/** One island dot: both = full, one = half, a weekend or REST day without a check-in = rest (dashed). */
export function dotKind(d: ActivityDay): DotKind {
  if (d.plan_confirmed && d.reviewed) return 'full'
  if (checkedIn(d)) return 'half'
  return d.rest || isWeekend(d.date) ? 'rest' : 'empty'
}

/** One year-grid square: highlights + plan + review, in five amber levels; an empty REST day is its own kind. */
export function gridLevel(d: ActivityDay): 0 | 1 | 2 | 3 | 4 | 'rest' {
  const score = d.captures + (d.plan_confirmed ? 1 : 0) + (d.reviewed ? 1 : 0)
  if (score === 0) return d.rest ? 'rest' : 0
  return score === 1 ? 1 : score <= 3 ? 2 : score <= 5 ? 3 : 4
}

/** Columns of 7 (Sunday first); the first column is padded with nulls before the first day. */
export function weekColumns(days: ActivityDay[]): (ActivityDay | null)[][] {
  if (!days.length) return []
  const cells: (ActivityDay | null)[] = [...Array<null>(parseLocal(days[0].date).getDay()).fill(null), ...days]
  const out: (ActivityDay | null)[][] = []
  for (let i = 0; i < cells.length; i += 7) out.push(cells.slice(i, i + 7))
  return out
}

/** Offer the evening review once: after EVENING_REVIEW_AT, today without a review, not yet offered today. */
export const eveningOfferDue = (now: Date, reviewed: boolean, offeredOn: string | null, at = EVENING_REVIEW_AT) =>
  !reviewed && offeredOn !== localDate(now) && now.getHours() * 60 + now.getMinutes() >= at

/**
 * Tracks which local date the page shows. `check()` re-reads the clock and,
 * when the date has moved (midnight, a laptop woken next morning), calls
 * `onNewDay` once and answers true.
 */
export function dayWatcher(now: () => Date, onNewDay: (date: string) => void) {
  let shown = localDate(now())
  return {
    today: () => shown,
    check: () => {
      const date = localDate(now())
      if (date === shown) return false
      shown = date
      onNewDay(date)
      return true
    },
  }
}

type Num = Record<string, unknown>
const nums = (o: Num, ks: string[]) => ks.every((k) => typeof o[k] === 'number' && Number.isFinite(o[k]))

/**
 * A Daily Sync observation as an i18n key and its numbers (sai/runtime/daily.py
 * `observations`). null: an unknown key, bad counts, or an item the person
 * edited (an edit supersedes; their own words are shown then).
 */
export function inferenceMessage(item: { supersedes?: string | null; metadata?: Record<string, unknown> }):
  { key: string; counts: Record<string, number> } | null {
  if (item.supersedes) return null
  const key = item.metadata?.inference_key
  const c = item.metadata?.counts
  if (!c || typeof c !== 'object') return null
  const counts = c as Num
  if (key === 'daily.plan_follow_through' && nums(counts, ['days', 'planned', 'finished'])) return { key, counts: counts as Record<string, number> }
  if (key === 'daily.energy_by_weekday' && nums(counts, ['weekday', 'reviews_on_weekday', 'average_energy', 'reviews_total', 'overall_average_energy'])
    && Number.isInteger(counts.weekday) && (counts.weekday as number) >= 0 && (counts.weekday as number) <= 6) return { key, counts: counts as Record<string, number> }
  return null
}

/** Python weekday (0 = Monday) as a local date string of that weekday (2026-10-19 is a Monday). */
export const pythonWeekdayDate = (wd: number) => `2026-10-${19 + wd}`

/** SPEC daily_sync: at most 3 items, each text 1-200 characters (the server checks the same). */
export const MAX_ITEMS = 3
export const MAX_ITEM_TEXT = 200

/** The text an item would be saved with, or null when the server would refuse it. */
export const itemText = (raw: string) => {
  const text = raw.trim()
  return text && text.length <= MAX_ITEM_TEXT ? text : null
}

/** Picker rows that match the query (label or note, any case), split into projects and highlights. */
export function filterSources(sources: DailyPickSource[], query: string) {
  const q = query.trim().toLowerCase()
  const hit = (s: DailyPickSource) => !q || `${s.label} ${s.note ?? ''}`.toLowerCase().includes(q)
  const rows = sources.filter(hit)
  return { projects: rows.filter((s) => s.kind === 'PROJECT'), highlights: rows.filter((s) => s.kind === 'EXCERPT') }
}

const PLAN_ERROR_CODES = new Set(['source_not_found', 'invalid_source', 'text_required', 'text_must_be_text', 'text_too_long', 'too_many_items'])

/** The saiDaily i18n key that says why a plan save failed. */
export function planErrorKey(err: unknown): string {
  if (!(err instanceof RuntimeHttpError)) return 'error.save'
  if (err.status === 409) return 'error.conflict'
  return err.code && PLAN_ERROR_CODES.has(err.code) ? `error.code.${err.code}` : 'error.save'
}

/** What a plan item's one-line "Basis:" says (DAILY-DRAFT-CLARITY). */
export type Basis =
  | { kind: 'PROJECT'; name: string }
  /** `quote` is the full highlight text, for a tooltip; `id` opens it. */
  | { kind: 'EXCERPT'; id: string; quote: string }
  | { kind: 'unknown' }

const same = (a: string, b: string) => a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase()

/**
 * The basis line of a plan item, or null when it would only repeat the item:
 * a project whose name is the item's text says nothing new.
 */
export function basisOf(source: DailySource, itemText: string, projects: ReadonlyMap<string, string>, highlights: readonly { id: string; quote: string }[]): Basis | null {
  if (source.kind === 'PROJECT') {
    const name = projects.get(source.ref)
    if (name === undefined) return { kind: 'unknown' }
    return same(name, itemText) ? null : { kind: 'PROJECT', name }
  }
  const h = highlights.find((x) => x.id === source.ref)
  return h ? { kind: 'EXCERPT', id: h.id, quote: h.quote } : { kind: 'unknown' }
}
