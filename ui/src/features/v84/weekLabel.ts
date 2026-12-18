/** Which week a review is showing, judged on calendar dates (Monday through Sunday). */

export type WeekPlace = 'this' | 'last' | 'other'

function utcDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d))
}

function isoOf(date: Date): string {
  return date.toISOString().slice(0, 10)
}

/** Monday of the week that contains `iso` (YYYY-MM-DD). Sunday belongs to the week that started six days earlier. */
export function mondayOf(iso: string): string {
  const date = utcDate(iso)
  const sinceMonday = (date.getUTCDay() + 6) % 7
  date.setUTCDate(date.getUTCDate() - sinceMonday)
  return isoOf(date)
}

export function shiftDays(iso: string, days: number): string {
  const date = utcDate(iso)
  date.setUTCDate(date.getUTCDate() + days)
  return isoOf(date)
}

/** `today` and `weekStart` are local calendar dates. `weekStart` is that week's Monday. */
export function weekPlace(today: string, weekStart: string): WeekPlace {
  const current = mondayOf(today)
  if (weekStart === current) return 'this'
  if (weekStart === shiftDays(current, -7)) return 'last'
  return 'other'
}

function monthDay(iso: string): string {
  return `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`
}

/** The week's dates. A week that crosses a year keeps both years, so 12/29–1/4 is not ambiguous. */
export function weekRange(start: string, end: string): string {
  if (start.slice(0, 4) === end.slice(0, 4)) return `${monthDay(start)}–${monthDay(end)}`
  return `${start.slice(0, 4)}/${monthDay(start)}–${end.slice(0, 4)}/${monthDay(end)}`
}
