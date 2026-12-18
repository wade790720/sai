import { fetchJson } from './http'
import type { SelfItemView } from './knowledge'

export type ActivityDay = { date: string; captures: number; plan_confirmed: boolean; reviewed: boolean; rest: boolean }
/** A Personal Context item as /v1/context returns it, with the metadata an inference carries. */
export type ContextItem = SelfItemView & { metadata?: Record<string, unknown> }

export type LetterSentence = { text: string; refs: string[] }
export type LetterEvidence = {
  kind: 'change' | 'context'
  label: string
  at?: string
  change_kind?: string
  category?: string
}
export type DailyLetter = {
  date: string
  since: string
  /** End of the change-log window the counts were taken from. Absent on a letter stored before it was kept. */
  through?: string
  total: number
  /** Change-log rows since the last letter, by kind. Never from a model. */
  counts: Record<string, number>
  /** From the claim store and the job stores, for the same window. Missing on a letter stored before they existed; null when the store could not be read. */
  contradictions?: number | null
  background_jobs?: number | null
  status: 'written' | 'failed' | 'empty'
  paragraphs: LetterSentence[][]
  insight: LetterSentence | null
  /** `context_id` is the Personal Context candidate the Owner's answer became. */
  questions: (LetterSentence & { context_id?: string })[]
  evidence: Record<string, LetterEvidence>
}

/** Writes the answer as a Personal Context candidate and returns the letter with that question answered. */
export async function runtimeLetterAnswer(date: string, index: number, text: string): Promise<DailyLetter> {
  const data = await fetchJson<{ ok: boolean; letter: DailyLetter }>('/v1/letter/answer', { method: 'POST', body: JSON.stringify({ date, index, text }) })
  return data.letter
}

/** Today's letter. The server writes it once per local day; `retry` asks again only after a failed attempt. */
export async function runtimeLetter(retry = false): Promise<DailyLetter> {
  const offset = -new Date().getTimezoneOffset()
  const data = await fetchJson<{ ok: boolean; letter: DailyLetter }>(`/v1/letter/today?tz_offset_minutes=${offset}${retry ? '&retry=1' : ''}`)
  return data.letter
}

/** Oldest first, ending today in the person's local time. */
export async function runtimeActivityYear(days = 371): Promise<ActivityDay[]> {
  const offset = -new Date().getTimezoneOffset()
  const data = await fetchJson<{ ok: boolean; days: ActivityDay[] }>(`/v1/activity/year?days=${days}&tz_offset_minutes=${offset}`)
  return data.days || []
}

export interface WeeklyEvidence {
  id: string
  kind: 'change' | 'review' | 'recall' | 'observation'
  at: string
  text: string
  /** Present on a change row so the screen can open the same place the timeline would. */
  change_kind?: string
  subject_kind?: string
  subject_id?: string
  refs?: string[]
}

/** One local week (Monday to Sunday). Numbers and evidence are records; the summary is a model's text, every sentence citing evidence ids. */
export interface WeeklyReview {
  week: { start: string; end: string }
  numbers: {
    changes: number; changes_by_kind: Record<string, number>; reviews: number; plans_confirmed: number
    plan_items: number; plan_items_done: number; recall_answers: number; observations: number; empty: boolean
  }
  evidence: WeeklyEvidence[]
  /** Monday of the newest finished week that holds a record; null until there is one. */
  latest_ended_week: string | null
  summary: { sentences: { text: string; cites: string[] }[]; at: string | null; route: string | null; stale: boolean } | null
}

/** `week` is any local date inside the week; omitted means the current local week. Never calls a model. */
export async function runtimeWeeklyReview(week?: string): Promise<WeeklyReview> {
  const q = `${week ? `week=${week}&` : ''}tz_offset_minutes=${-new Date().getTimezoneOffset()}`
  const data = await fetchJson<{ ok: boolean } & WeeklyReview>(`/v1/reviews/weekly?${q}`)
  return data
}

/** Asks the model for the week's summary. Rejects when the model fails; the numbers stay. */
export async function runtimeWriteWeeklySummary(week: string): Promise<WeeklyReview> {
  return fetchJson<{ ok: boolean } & WeeklyReview>('/v1/reviews/weekly', {
    method: 'POST',
    body: JSON.stringify({ week, tz_offset_minutes: -new Date().getTimezoneOffset() }),
  })
}

/** One row of the change log (GET /v1/changes). `summary` is English and carries titles, so the screen builds its own sentence. */
export interface ChangeRow { id: string; at: string; kind: string; subject_kind: string; subject_id: string; summary: string; refs: string[] }

/** Rows between two local dates (inclusive, either may be omitted), oldest first. */
export async function runtimeChanges(range: { since?: string; until?: string }): Promise<ChangeRow[]> {
  const q = new URLSearchParams({ tz_offset_minutes: String(-new Date().getTimezoneOffset()) })
  if (range.since) q.set('since', range.since)
  if (range.until) q.set('until', range.until)
  return (await fetchJson<{ ok: boolean; changes: ChangeRow[] }>(`/v1/changes?${q}`)).changes
}
