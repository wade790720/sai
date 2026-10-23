import { describe, expect, it } from 'vitest'
import type { ConversationMessage } from '../../../lib/runtimeApi'
import { collapseWs, locateQuote, matchServerIds, pointAt, quoteHash, quoteText } from './anchor'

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

// vitest runs without jsdom here: a minimal node tree with the shape MarkdownMessage +
// CitationMark render (React splits the chip's "[{n}]" into "[", "5", "]").
type Fake = { nodeType: number; nodeName: string; data?: string; cls?: string; childNodes: Fake[]; matches: (sel: string) => boolean }
const txt = (data: string): Fake => ({ nodeType: 3, nodeName: '#text', data, childNodes: [], matches: () => false })
const el = (name: string, ...kids: Array<Fake | string>): Fake => {
  const node: Fake = {
    nodeType: 1,
    nodeName: name.toUpperCase(),
    childNodes: kids.map((k) => (typeof k === 'string' ? txt(k) : k)),
    matches: (sel) => (sel.includes('.sai-cite') && node.cls === 'sai-cite') || (sel.includes('button') && node.nodeName === 'BUTTON'),
  }
  return node
}
const chip = (n: string, open = false) => Object.assign(el('span', el('span', '[', n, ']'), ...(open ? [el('span', '來源標題「摘要」')] : [])), { cls: 'sai-cite' })
const frag = (...kids: Fake[]): Node => ({ nodeType: 11, nodeName: '#document-fragment', childNodes: kids, matches: () => false }) as unknown as Node

describe('quoteText (the quote sent for a selection)', () => {
  const owner = frag(
    el('h3', '6. 損失厭惡（Loss Aversion）'),
    txt('\n'),
    el('p', el('strong', '說明'), '：人對失去的痛苦。文字說「兩倍」', chip('5'), '，視覺則以對比呈現 ', chip('6', true), '。', el('strong', '行銷應用'), '：'),
    txt('\n'),
    el('ul', txt('\n'), el('li', '使用「錯過即失」的語句', el('ul', el('li', '限時優惠倒數'))), el('li', '第二點')),
  )

  it('drops citation chips (and an open chip preview) and breaks lines at blocks', () => {
    expect(quoteText(owner)).toBe('6. 損失厭惡（Loss Aversion）\n說明：人對失去的痛苦。文字說「兩倍」，視覺則以對比呈現 。行銷應用：\n使用「錯過即失」的語句\n限時優惠倒數\n第二點')
  })

  it('drops buttons, keeps <br> as a line break and collapses other whitespace', () => {
    expect(quoteText(frag(el('p', '  a\t b', el('br'), 'c'), el('div', el('button', 'Copy'), el('pre', 'x  y'))))).toBe('a b\nc\nx y')
  })

  it('locates the chip-free quote in the rendered text, which still has the chips', () => {
    const rendered = '6. 損失厭惡（Loss Aversion）說明：人對失去的痛苦。文字說「兩倍」[5]，視覺則以對比呈現 [6]。行銷應用：'
    const quote = quoteText(frag(el('p', '「兩倍」', chip('5'), '，視覺則以對比呈現 ', chip('6'), '。行銷')))
    const start = rendered.indexOf('「兩倍」')
    const end = rendered.indexOf('應用')
    expect(locateQuote(rendered, quote, start, end)).toEqual({ start, end })
    expect(locateQuote(rendered, quote)).toEqual({ start, end })
    expect(locateQuote(rendered, '[5]')).toBeNull()
  })
})

