import { describe, expect, it } from 'vitest'
import type { ConversationMessage } from '../../../lib/runtimeApi'
import { collapseWs, locateQuote, matchServerIds, pointAt, quoteHash } from './anchor'

// Rendered text of a message body: text nodes joined, no break between blocks.
const TEXT = 'Pricing is a signal.Anchoring sets the frame.\nPricing is a signal again.'

describe('locateQuote', () => {
  it('keeps the stored offsets when they still hold the quote', () => {
    const start = TEXT.indexOf('Anchoring')
    expect(locateQuote(TEXT, 'Anchoring sets the frame.', start, start + 25)).toEqual({ start, end: start + 25 })
  })

  it('trims edge whitespace and ignores line breaks a selection adds between blocks', () => {
    const start = TEXT.indexOf('frame.') // "frame.\nPricing" in text nodes
    expect(locateQuote(TEXT, 'frame.\n\nPricing', start, start + 14)).toEqual({ start, end: start + 14 })
    expect(locateQuote(' a b ', 'a b', 0, 5)).toEqual({ start: 1, end: 4 })
  })

  it('falls back to the first occurrence when the offsets no longer match', () => {
    expect(locateQuote(TEXT, 'Pricing is a signal', 30, 49)).toEqual({ start: 0, end: 19 })
    expect(locateQuote(TEXT, 'is a  signal again', undefined, undefined)).toEqual({ start: TEXT.indexOf('is a signal again'), end: TEXT.length - 1 })
  })

  it('returns null when the quote is gone or empty, or the offsets are out of range', () => {
    expect(locateQuote(TEXT, 'not in this message', 0, 5)).toBeNull()
    expect(locateQuote(TEXT, '   ', 0, 3)).toBeNull()
    expect(locateQuote('short', 'short', 3, 99)).toEqual({ start: 0, end: 5 })
  })
})

describe('pointAt', () => {
  const lengths = [5, 0, 7, 3] // "Hello" "" "Pricing" "abc"
  it('maps a rendered offset to a text node and an offset inside it', () => {
    expect(pointAt(lengths, 0, false)).toEqual({ index: 0, offset: 0 })
    expect(pointAt(lengths, 8, false)).toEqual({ index: 2, offset: 3 })
    expect(pointAt(lengths, 15, true)).toEqual({ index: 3, offset: 3 })
  })
  it('puts a start on the next node and an end on the previous node at a boundary', () => {
    expect(pointAt(lengths, 5, false)).toEqual({ index: 2, offset: 0 })
    expect(pointAt(lengths, 5, true)).toEqual({ index: 0, offset: 5 })
  })
  it('returns null past the end', () => {
    expect(pointAt(lengths, 16, true)).toBeNull()
    expect(pointAt([], 0, false)).toBeNull()
  })
})

describe('quote hash input', () => {
  it('collapses whitespace like the runtime', () => {
    expect(collapseWs('  a\n\n b\t c  ')).toBe('a b c')
    expect(collapseWs('　中文 重點 ')).toBe('中文 重點')
  })
  it('hashes the collapsed quote as sha256 hex', async () => {
    // sha256("abc")
    expect(await quoteHash('  abc \n')).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })
})

describe('matchServerIds', () => {
  const m = (id: string, role: string, content: string, run_id?: string): ConversationMessage =>
    ({ id, role, content, run_id, thread_id: 't', workspace_id: 'w', created_at: '' })
  it('maps the fresh turn from the newest message back', () => {
    const local = [m('msg_1', 'USER', 'hi'), m('msg_2', 'ASSISTANT', 'hello', 'r1'), m('pending-9', 'USER', 'next '), m('assistant-r2', 'ASSISTANT', 'reply', 'r2')]
    const server = [m('msg_2', 'ASSISTANT', 'hello', 'r1'), m('msg_3', 'USER', 'next'), m('msg_4', 'ASSISTANT', 'reply', 'r2')]
    expect(matchServerIds(local, server)).toEqual({ 'pending-9': 'msg_3', 'assistant-r2': 'msg_4' })
  })
  it('stops at the first mismatch instead of guessing', () => {
    const local = [m('pending-1', 'USER', 'a'), m('assistant-r9', 'ASSISTANT', 'x', 'r9')]
    const server = [m('msg_1', 'USER', 'a'), m('msg_2', 'ASSISTANT', 'x', 'other')]
    expect(matchServerIds(local, server)).toEqual({})
  })
})
