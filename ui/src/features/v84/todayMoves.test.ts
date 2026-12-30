import { describe, expect, it } from 'vitest'
import '../../i18n'
import type { DailyLetter } from '../../lib/runtimeApi'
import type { TimelineItem } from './timeline'
import { letterReportsActivity } from './letter'
import { rowsToShow, weekBlock } from './todayMoves'
import { resolveChanges } from './timeline'

const quiet: DailyLetter = {
  date: '2026-12-18', since: '2026-12-17T00:00:00+00:00', through: '2026-12-18T01:00:00+00:00',
  total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {},
}

const read = (n: number): DailyLetter => ({ ...quiet, status: 'written', total: n, counts: { source_imported: n } })

const item = (kind: string, go: string | null, name: string | null = null): TimelineItem => ({
  id: `${kind}-${go ?? 'x'}`, at: '2026-12-18T01:00:00+00:00', kind, name, go,
})

describe('today week block uses the letter', () => {
  it('a quiet letter says the week is empty, and a letter that counted sources does not', () => {
    expect(letterReportsActivity(quiet)).toBe(false)
    expect(weekBlock(quiet, null)).toContain('這一週還沒有紀錄')
    expect(weekBlock(read(8), null)).not.toContain('還沒有紀錄')
    expect(weekBlock(read(8), null)).toBe('')
    expect(letterReportsActivity({ ...quiet, contradictions: 1 })).toBe(true)
    expect(weekBlock({ ...quiet, contradictions: 1 }, [])).not.toContain('還沒有紀錄')
  })

  it('lists a kind only when every counted row opens', () => {
    const eight = Array.from({ length: 8 }, (_, i) => item('source_imported', `src:s${i}`, `來源 ${i}`))
    const html = weekBlock(read(8), eight)
    expect(html).toContain('匯入來源')
    expect(html).toContain('data-go="src:s0"')
    expect(html.match(/data-go=/g)).toHaveLength(8)
    expect(html).not.toContain('還沒有紀錄')
    expect(weekBlock(read(8), eight.slice(0, 7))).toBe('')
    expect(rowsToShow({ source_imported: 1, concept_created: 1 }, [
      item('source_imported', 'src:s', '筆記'),
      item('concept_created', null, '概念'),
    ]).map((it) => it.kind)).toEqual(['source_imported'])
  })

  it('counts a file called Personal and says no name of it', () => {
    const row = { at: '2026-12-18T01:00:00+00:00', kind: 'source_imported', subject_kind: 'source', refs: [] }
    const items = resolveChanges([
      { ...row, id: 'a', subject_id: 'mine', summary: 'Imported: a personal file', personal: true },
      { ...row, id: 'b', subject_id: 'open', summary: 'Imported: 成本' },
    ], { concept: () => undefined, domain: () => undefined, source: (id) => ({ name: id === 'mine' ? '私人日記' : '成本', go: `src:${id}` }) })
    const html = weekBlock(read(2), items)
    expect(html).toContain('匯入來源：一個個人檔案')
    expect(html).toContain('匯入來源 「成本」')
    expect(html).not.toContain('私人日記')
    expect(html.match(/data-go=/g)).toHaveLength(1)
  })
})
