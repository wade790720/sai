/**
 * @vitest-environment happy-dom
 *
 * Opening an answer with no highlight in it (the library's 「引用過它的回答」): the thread opens,
 * the answer scrolls into view, and the whole answer is outlined for a moment.
 */
import { act, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../../components/Toast'
import { HighlightProvider, useHighlights } from './HighlightStore'
import { useChatHighlights } from './useChatHighlights'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

type Open = (thread: string, message: string, excerpt?: string) => void

function Thread({ go }: { go: (open: Open) => void }) {
  const rootRef = useRef<HTMLDivElement | null>(null)
  useChatHighlights(rootRef, 't1', [])
  const { openSource } = useHighlights()
  useEffect(() => go((thread_id, message_id, excerpt_id) => openSource({ thread_id, message_id, excerpt_id })), [go, openSource])
  return (
    <div ref={rootRef}>
      <div data-message-id="m1"><div className="sai-msg"><div className="sai-prose">前一則有一句重點</div></div></div>
      <div data-message-id="m2">被引用的回答</div>
    </div>
  )
}

it('scrolls to the answer and outlines it, then lets the outline go', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline') }))
  const openThread = vi.fn(async () => true)
  let open: (thread: string, message: string) => void = () => undefined
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<MemoryRouter><ToastProvider><HighlightProvider openThread={openThread}><Thread go={(f) => { open = f }} /></HighlightProvider></ToastProvider></MemoryRouter>)
  })
  const answer = host.querySelector<HTMLElement>('[data-message-id="m2"]')!
  const scroll = vi.fn()
  answer.scrollIntoView = scroll
  vi.useFakeTimers()
  await act(async () => { open('t1', 'm2') })
  await act(async () => { await vi.advanceTimersByTimeAsync(200) })
  expect(openThread).toHaveBeenCalledWith('t1')
  expect(scroll).toHaveBeenCalledTimes(1)
  expect(answer.classList.contains('is-focus')).toBe(true)
  expect(host.querySelector('[data-message-id="m1"]')!.classList.contains('is-focus')).toBe(false)
  await act(async () => { await vi.advanceTimersByTimeAsync(2500) })
  expect(answer.classList.contains('is-focus')).toBe(false)
  vi.useRealTimers()
  await act(async () => { root.unmount() })
  host.remove()
})

const excerpt = {
  id: 'ex1', quote: '重點', note: '', intent: 'INSIGHT', quote_origin: 'USER_SELECTION', source_state: 'AVAILABLE',
  anchor: { kind: 'chat', thread_id: 't1', message_id: 'm1', start: 6, end: 8 },
  filing: { concept_ref: null, status: null, origin: null }, links: [], created_at: '', updated_at: '', revision: 1, status: 'ACTIVE',
}

it('lets the outline go even when a highlight opens before it fades', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (String(url).includes('/v1/highlights')) return new Response(JSON.stringify({ ok: true, count: 1, items: [excerpt] }))
    throw new Error('offline')
  }))
  let open: Open = () => undefined
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}><Thread go={(f) => { open = f }} /></HighlightProvider></ToastProvider></MemoryRouter>)
  })
  await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
  host.querySelectorAll<HTMLElement>('[data-message-id], .sai-prose').forEach((el) => { el.scrollIntoView = vi.fn() })
  vi.useFakeTimers()
  await act(async () => { open('t1', 'm2') })
  await act(async () => { await vi.advanceTimersByTimeAsync(200) })
  expect(host.querySelector('[data-message-id="m2"]')!.classList.contains('is-focus')).toBe(true)
  // Within the 2.4 s outline, a highlight in the same thread opens and flashes.
  await act(async () => { open('t1', 'm1', 'ex1') })
  await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
  expect(host.querySelector('.is-focus')).toBeNull()
  vi.useRealTimers()
  await act(async () => { root.unmount() })
  host.remove()
})
