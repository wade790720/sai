/**
 * @vitest-environment happy-dom
 *
 * The peek card is 320 px wide in CSS. Placement must use that real width, so a pin at the right
 * edge of a 1440 px window leaves the whole card, including its open button, on screen.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import type { Excerpt } from '../../../lib/runtimeApi'
import { StickyPeek } from './Sticky'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

const ex = {
  id: 'ex1', quote: '重點', note: 'n', intent: 'INSIGHT', anchor: { kind: 'chat', thread_id: 't', message_id: 'm', start: 0, end: 2, quote_hash: 'h' },
  filing: { concept_ref: null, status: null, origin: null }, links: [], created_at: '2026-01-01T00:00:00Z', revision: 1,
} as unknown as Excerpt

it('keeps the whole card inside the window when the pin sits at the right edge', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(320)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(200)
  vi.stubGlobal('innerWidth', 1440)
  vi.stubGlobal('innerHeight', 900)
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<StickyPeek ex={ex} rect={new DOMRect(1410, 400, 20, 20)} onOpen={() => undefined} onEnter={() => undefined} onLeave={() => undefined} />)
  })
  const card = host.querySelector<HTMLElement>('.sn-hl-sticky')!
  expect(parseFloat(card.style.left) + 320).toBeLessThanOrEqual(1440 - 12)
  await act(async () => { root.unmount() })
  host.remove()
})

it('keeps the whole card inside a 320 px window', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(320)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(200)
  vi.stubGlobal('innerWidth', 320)
  vi.stubGlobal('innerHeight', 640)
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<StickyPeek ex={ex} rect={new DOMRect(150, 400, 20, 20)} onOpen={() => undefined} onEnter={() => undefined} onLeave={() => undefined} />)
  })
  const left = parseFloat(host.querySelector<HTMLElement>('.sn-hl-sticky')!.style.left)
  expect(left).toBeGreaterThanOrEqual(12)
  await act(async () => { root.unmount() })
  host.remove()
})
