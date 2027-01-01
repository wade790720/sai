/**
 * @vitest-environment happy-dom
 */
import type { ElementContent } from 'hast'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { PartsWorker } from '../../../test/partsWorker'
import { DrawnInParts, OriginalMarkdown } from './OriginalMarkdown'
import { partsOf } from './originalParts'
import { PlainText } from './PlainText'
import { piecesOf } from './textPieces'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLElement
beforeEach(async () => {
  await setAppLocale('zh-TW')
  vi.stubGlobal('Worker', PartsWorker)
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const settle = (ms = 5) => act(async () => { await new Promise((r) => setTimeout(r, ms)) })
async function draw(content: string, onDrawn?: () => void) {
  await act(async () => { root.render(<DrawnInParts content={content} onDrawn={onDrawn} />) })
  for (let i = 0; i < 200 && host.querySelector('[role="status"]'); i++) await settle()
  expect(host.querySelector('[role="status"]')).toBeNull()
}
const drawn = () => host.querySelector('.lmd')
const plain = () => host.querySelector('.lplain')
const why = () => host.querySelector('[data-testid="v85-original-plain"]')?.textContent

const long = (sections: number) => `前言[^late]，見 [文件][far]。\n\n${Array.from({ length: sections }, (_, i) => `## 節 ${i}\n\n第 *${i}* 段。\n\n- 甲 ${i}\n  - 乙\n`).join('\n')}\n<b>原樣</b>\n\n| 欄 | 值 |\n| --- | --- |\n| 甲 | 乙 |\n\n[far]: https://a.example/far\n[^late]: 註在最後。\n`

it.each([
  ['a long file with a link and a footnote defined at its end', long(16)],
  ['one list longer than a part', Array.from({ length: 110 }, (_, i) => `- 第 ${i} 箱`).join('\n')],
  ['one table longer than a part', `| 欄 | 值 |\n| --- | --- |\n${'| 甲 | 乙 |\n'.repeat(40)}`],
  ['a long list in a quote in a list', `- 前\n\n  > 引\n${'  > - 甲\n'.repeat(110)}\n- 後\n`],
  ['code, HTML, pictures and unsafe links', '```js\nlet a\n```\n\n<i>x</i>\n\n![圖](https://a.example/a.png)\n\n[壞](javascript:alert(1)) https://a.example\n\n1. 一\n\n   二\n\n---\n\n> 引用\n'],
  ['an empty file', ''],
])('%s is drawn as in one piece', async (name, content) => {
  vi.stubGlobal('Worker', class extends PartsWorker { limit = 100 })
  await draw(content)
  if (name.includes('long')) expect([...partsOf(content, 100)].length).toBeGreaterThan(1)
  for (const part of host.querySelectorAll('.lpart')) part.replaceWith(...part.childNodes)
  const inParts = drawn()?.innerHTML
  act(() => root.render(<OriginalMarkdown content={content} />))
  expect(inParts).toBe(drawn()?.innerHTML)
})

const count = (nodes: ElementContent[]): number => nodes.reduce((sum, n) => sum + ('children' in n ? 1 + count(n.children) : 0), 0)
it.each([
  ['a long file', long(160)],
  ['one list', '- 甲\n'.repeat(1100)],
  ['one table', `| 欄 | 值 |\n| --- | --- |\n${'| 甲 | 乙 |\n'.repeat(400)}`],
  ['one paragraph', '**甲** 乙\n'.repeat(1100)],
  ['a list in a quote in a list', `- 前\n\n  > 引\n${'  > - 甲\n'.repeat(1100)}\n- 後\n`],
])('%s reaches the page in parts of a limited size', (_, content) => {
  const parts = [...partsOf(content)]
  expect(parts.length).toBeGreaterThan(1)
  for (const part of parts) expect('nodes' in part && count(part.nodes)).toBeLessThanOrEqual(1002)
  expect(parts.map((part) => 'last' in part && part.last)).toEqual(parts.map((_, i) => i === parts.length - 1))
})

it.each([
  ['quotes', '>'.repeat(2000) + ' 甲'],
  ['lists on one line', '- '.repeat(200) + '甲'],
  ['a list in steps', Array.from({ length: 60 }, (_, i) => `${'  '.repeat(i)}- 甲`).join('\n')],
])('%s too deep for a page show as their text, and the rest keeps its layout', async (_, deep) => {
  await draw(`# 前\n\n${deep}\n\n# 後\n`)
  expect([...host.querySelectorAll('h1')].map((h) => h.textContent)).toEqual(['前', '後'])
  expect(plain()?.textContent?.trim()).toBe(deep)
  expect(why()).toContain('層數太多')
})

it.each([
  ['很長', '字'.repeat(300_001)],
  ['很多格', `|${'甲|'.repeat(300)}\n|${'-|'.repeat(300)}\n${'|乙\n'.repeat(60)}`],
])('the limits of the source page hold here too (%s)', async (reason, content) => {
  await draw(content)
  expect(drawn()).toBeNull()
  expect(plain()?.textContent).toBe(content)
  expect(why()).toContain(reason)
})

it('the data of a picture is not counted as length', () => {
  const [part] = partsOf(`# 圖\n\n![圖](data:image/png;base64,${'A'.repeat(300_001)})\n`)
  expect('nodes' in part!).toBe(true)
})

it('a parser that does not answer is stopped, and the whole text shows', async () => {
  const terminate = vi.fn()
  vi.stubGlobal('Worker', class { postMessage() {} terminate = terminate })
  vi.useFakeTimers()
  const onDrawn = vi.fn()
  await act(async () => { root.render(<DrawnInParts content="# 一" onDrawn={onDrawn} />) })
  expect([plain(), onDrawn.mock.calls.length]).toEqual([null, 0])
  await act(async () => { vi.advanceTimersByTime(60_000) })
  expect([plain()?.textContent, why(), terminate.mock.calls.length > 0, onDrawn.mock.calls.length]).toEqual(['# 一', '這份原文的排版做不出來，所以只顯示文字。', true, 1])
})

it('a parser that breaks leaves the whole text', async () => {
  vi.stubGlobal('Worker', class {
    onerror: ((e: Event) => void) | null = null
    postMessage() { queueMicrotask(() => this.onerror?.(new Event('error'))) }
    terminate() {}
  })
  await draw('# 一\n\n二')
  expect(plain()?.textContent).toBe('# 一\n\n二')
})

it('a browser that starts no worker shows the whole text', async () => {
  vi.stubGlobal('Worker', class { constructor() { throw new DOMException('blocked', 'SecurityError') } })
  await draw('# 一\n\n二')
  expect([plain()?.textContent, why()]).toEqual(['# 一\n\n二', '這份原文的排版做不出來，所以只顯示文字。'])
})

it('another text takes the place of the one before it', async () => {
  await draw('舊的')
  await draw('新的')
  expect(drawn()?.textContent).toBe('新的')
})

it('the copy without cuts works on after one of two texts leaves', () => {
  const live = new Set<unknown>()
  vi.spyOn(document, 'addEventListener').mockImplementation((type, listener) => { if (type === 'copy') live.add(listener) })
  vi.spyOn(document, 'removeEventListener').mockImplementation((type, listener) => { if (type === 'copy') live.delete(listener) })
  act(() => root.render(<><PlainText key="a" text="甲" /><PlainText key="b" text="乙" /></>))
  act(() => root.render(<PlainText key="b" text="乙" />))
  vi.restoreAllMocks()
  expect(live.size).toBe(1)
})

it('leaving the page stops the parser', async () => {
  const terminate = vi.fn()
  vi.stubGlobal('Worker', class { postMessage() {} terminate = terminate })
  await act(async () => { root.render(<DrawnInParts content="一" />) })
  expect(terminate).not.toHaveBeenCalled()
  act(() => root.render(null))
  expect(terminate).toHaveBeenCalled()
})

const MIXED = '甲a '
const LONG_RUN = MIXED.repeat(5000)
it.each([
  ['a paragraph', (long: string) => long, 'p'],
  ['one bold line', (long: string) => `**${long.trim()}**`, 'strong'],
  ['a list item with a list in it', (long: string) => `- ${long}\n  - 乙`, 'li'],
  ['code on one line', (long: string) => '```\n' + long + '\n```', 'code'],
  ['code of a language', (long: string) => '```js\n' + long + '\n```', 'pre'],
  ['HTML left as text', (long: string) => `<b>${long}</b>\n\n<i>${long}</i>`, '.lmd'],
])('no run of text is longer than the browser can lay out: %s', async (_, wrap, where) => {
  await draw(wrap(LONG_RUN))
  const pieces = [...host.querySelectorAll('.lpiece')]
  expect(pieces.length).toBeGreaterThan(2)
  for (const piece of pieces) expect(piece.textContent!.length).toBeLessThanOrEqual(5000)
  expect(pieces.every((piece) => piece.closest(where) || piece.querySelector(where))).toBe(true)
  const inPieces = drawn()?.textContent
  act(() => root.render(<OriginalMarkdown content={wrap(LONG_RUN)} />))
  expect(inPieces).toBe(drawn()?.textContent)
})

it.each([20_000, 400_000])('a plain text of %i characters shows every one of them, in pieces', async (size) => {
  const text = `${MIXED.repeat(size / 6)}\n${'第一行。\r\n\r\n'.repeat(size / 16)}`
  await act(async () => { root.render(<PlainText text={text} />) })
  expect(plain()?.textContent).toBe(text)
  expect(plain()!.children.length).toBeGreaterThan(1)
  expect(Math.max(...[...plain()!.children].map((c) => c.textContent!.length))).toBeLessThanOrEqual(5000)
})

it.each([
  ['an English paragraph after a sentence', 'The warehouse counts its stock every week. '.repeat(300), /[.] $/],
  ['words without a sentence end after a space', 'warehouse stock '.repeat(800), /\w $/],
  ['a line of emoji between two', `字${'👨‍👩‍👧'.repeat(2500)}`, /👨‍👩‍👧$/],
  ['letters with an accent after the accent', `字${'e\u0301'.repeat(6001)}`, /e\u0301$/],
  ['flags after a flag', `${'字'.repeat(4999)}${'🇹🇼'.repeat(3)}`, /字$/],
])('cuts %s', (_, text, end) => {
  const pieces = piecesOf(text)
  expect(pieces.length).toBeGreaterThan(1)
  expect(pieces.join('')).toBe(text)
  for (const piece of pieces.slice(0, -1)) expect(piece).toMatch(end)
})
