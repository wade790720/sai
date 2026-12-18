import type { ConversationThread } from '../../../lib/runtimeApi'

export type ThreadGroupKey = 'today' | 'yesterday' | 'week' | 'month' | 'older'

const ORDER: ThreadGroupKey[] = ['today', 'yesterday', 'week', 'month', 'older']

/** Local midnight `days` calendar days before `now`. setDate, not 86 400 000 ms,
 *  so a daylight-saving day still starts at midnight. */
function midnight(now: Date, days: number): number {
  const d = new Date(now)
  d.setHours(0, 0, 0, 0)
  d.setDate(d.getDate() - days)
  return d.getTime()
}

/** Groups by `updated_at` in local time, newest first; empty groups are left out.
 *  An unparseable date falls into 'older' rather than vanishing. */
export function groupThreads(
  threads: readonly ConversationThread[],
  now: Date = new Date(),
): { key: ThreadGroupKey; threads: ConversationThread[] }[] {
  const bounds: [ThreadGroupKey, number][] = [
    ['today', midnight(now, 0)],
    ['yesterday', midnight(now, 1)],
    ['week', midnight(now, 7)],
    ['month', midnight(now, 30)],
  ]
  const time = (th: ConversationThread) => {
    const ms = Date.parse(th.updated_at)
    return Number.isNaN(ms) ? -Infinity : ms
  }
  const buckets = new Map<ThreadGroupKey, ConversationThread[]>()
  for (const th of [...threads].sort((a, b) => time(b) - time(a))) {
    const key = bounds.find(([, start]) => time(th) >= start)?.[0] ?? 'older'
    buckets.set(key, [...(buckets.get(key) ?? []), th])
  }
  return ORDER.filter((k) => buckets.has(k)).map((key) => ({ key, threads: buckets.get(key)! }))
}

/** A row's last-update date: the time for today, month and day this year, the full date before. Blank when unparseable. */
export function threadDate(updatedAt: string, lang: string, now: Date = new Date()): string {
  const d = new Date(updatedAt)
  if (Number.isNaN(d.getTime())) return ''
  const opts: Intl.DateTimeFormatOptions = d.getTime() >= midnight(now, 0)
    ? { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }
    : d.getFullYear() === now.getFullYear()
      ? { month: 'numeric', day: 'numeric' }
      : { year: 'numeric', month: 'numeric', day: 'numeric' }
  return new Intl.DateTimeFormat(lang, opts).format(d)
}

const fold = (s: string) => s.normalize('NFKC').toLocaleLowerCase()

/** Client-side title search; a blank query keeps every thread. */
export function filterThreads(threads: readonly ConversationThread[], query: string): ConversationThread[] {
  const q = fold(query.trim())
  return q ? threads.filter((th) => fold(th.title || '').includes(q)) : [...threads]
}
