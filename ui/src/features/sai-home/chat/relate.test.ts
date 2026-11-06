import { describe, expect, it } from 'vitest'
import { highlightsFor } from './UsedLine'
import { relateOf } from './relate'

const item = { id: '1', display_id: '1', cite_id: 'S1', title: '深度工作', why: 'w' }

describe('relate layer', () => {
  it('ignores a message without the layer', () => {
    expect(relateOf(undefined)).toBeNull()
    expect(relateOf({ related: [item] })).toBeNull()
  })
  it('keeps the related items of a run', () => {
    expect(relateOf({ ran: true, related: [item], none: false })!.related).toEqual([item])
  })
  it('a run with no result has nothing to show', () => {
    expect(relateOf({ ran: true, related: [], none: true })!.related).toEqual([])
    expect(relateOf({ ran: false, reason: 'empty_catalogue', related: [] })!.related).toEqual([])
  })
  it('drops an entry without a cite id', () => {
    expect(relateOf({ ran: true, related: [{ title: 'x' }] })!.related).toEqual([])
  })
  it('still reads a row saved with the PERSONAL / WORLD split', () => {
    // Stored message rows keep question_type and manual; they load and the extra fields are ignored.
    expect(relateOf({ question_type: 'WORLD', ran: true, manual: true, related: [item] })).toEqual({
      ran: true, reason: null, none: true, related: [item],
    })
    expect(relateOf({ question_type: 'WORLD', ran: false, reason: 'world_not_strong', related: [] })!.related).toEqual([])
  })
  it('still counts highlights when a relate layer is present', () => {
    expect(highlightsFor({
      metadata: {
        relate: { ran: true, related: [], none: true },
        excerpts_used: [{ excerpt_id: 'e1' }],
      },
    })).toEqual([{ excerpt_id: 'e1', snippet: undefined }])
  })
})
