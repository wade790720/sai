import { describe, expect, it } from 'vitest'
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
  it('PERSONAL with nothing related says so', () => {
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: true, related: [], none: true })!)).toBe('empty')
  })
  it('WORLD: hidden after a Librarian none, the ask button when it did not run', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, related: [], none: true })!)).toBe('hidden')
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, reason: 'world_not_strong', related: [] })!)).toBe('ask')
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, manual: true, related: [] })!)).toBe('empty')
  })
  it('a saved manual result shows the block after a reload, never the button again', () => {
    expect(relateView(relateOf({ question_type: 'WORLD', ran: true, manual: true, related: [item] })!)).toBe('list')
    expect(relateView(relateOf({ question_type: 'WORLD', ran: false, manual: true, reason: 'empty_catalogue', related: [] })!)).toBe('empty')
  })
  it('PERSONAL with an empty catalogue says the data was not used', () => {
    expect(relateView(relateOf({ question_type: 'PERSONAL', ran: false, reason: 'empty_catalogue', related: [] })!)).toBe('empty')
  })
  it('drops an entry without a cite id', () => {
    expect(relateOf({ question_type: 'PERSONAL', ran: true, related: [{ title: 'x' }] })!.related).toEqual([])
  })
})
