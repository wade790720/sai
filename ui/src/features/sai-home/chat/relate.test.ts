import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { highlightsFor } from './UsedLine'
import { relateOf, relateView } from './relate'

const item = { id: '1', display_id: '1', cite_id: 'S1', title: '深度工作', why: 'w' }

describe('relate layer (RUNTIME-ANSWER-THEN-RELATE-001)', () => {
  it('ignores a message without the layer', () => {
    expect(relateOf(undefined)).toBeNull()
    expect(relateOf({ question_type: 'OTHER' })).toBeNull()
  })
  it('lists related items for either type', () => {
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: true, related: [item], none: false })!)).toBe('list')
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, related: [item], none: false })!)).toBe('list')
  })
  it('an automatic run with no result stays hidden', () => {
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: true, related: [], none: true })!)).toBe('hidden')
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: false, reason: 'invalid_json', related: [] })!)).toBe('hidden')
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: false, reason: 'empty_catalogue', related: [] })!)).toBe('hidden')
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, related: [], none: true })!)).toBe('hidden')
  })
  it('a manual run with no result says nothing else relates', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, manual: true, related: [] })!)).toBe('empty')
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: true, manual: true, related: [], none: true })!)).toBe('empty')
    // Nothing to compare is not a failure, so it is not the "try again" line.
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, manual: true, reason: 'empty_catalogue', related: [] })!)).toBe('empty')
  })
  it('a manual run that failed shows the error', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, manual: true, reason: 'invalid_json', related: [] })!)).toBe('error')
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: false, manual: true, reason: 'no_model', related: [] })!)).toBe('error')
  })
  it('WORLD that did not run shows the ask button', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, reason: 'world_not_strong', related: [] })!)).toBe('ask')
  })
  it('WORLD that already cited a library source hides the ask button', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, reason: 'world_already_cited', related: [] })!)).toBe('hidden')
  })
  it('a saved manual result with items stays a list', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, manual: true, related: [item] })!)).toBe('list')
  })
  it('drops an entry without a cite id', () => {
    expect(relateOf({ question_type: 'PERSONAL', ran: true, related: [{ title: 'x' }] })!.related).toEqual([])
  })
  it('still counts highlights when a relate layer is present', () => {
    expect(highlightsFor({
      metadata: {
        relate: { question_type: 'PERSONAL', ran: true, related: [], none: true },
        excerpts_used: [{ excerpt_id: 'e1' }],
      },
    })).toEqual([{ excerpt_id: 'e1', snippet: undefined }])
  })
  it('says the empty manual result in both languages', () => {
    const zh = JSON.parse(readFileSync(new URL('../../../locales/zh-TW/saiChat.json', import.meta.url), 'utf8'))
    const en = JSON.parse(readFileSync(new URL('../../../locales/en/saiChat.json', import.meta.url), 'utf8'))
    expect(zh.relate.none).toBe('沒有找到其他跟你有關的資料。')
    expect(en.relate.none).toBe('Nothing else in your data relates to this.')
  })
})
