/**
 * @vitest-environment happy-dom
 */
import { act, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { OpenAnswerProvider } from './OpenAnswerProvider'
import { useAnswerFocus, useOpenAnswer, type OpenAnswer } from './openAnswer'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.useRealTimers() })

function Thread({ go }: { go: (open: OpenAnswer) => void }) {
  const rootRef = useRef<HTMLDivElement | null>(null)
  useAnswerFocus(rootRef, [])
  const open = useOpenAnswer()
  useEffect(() => go(open), [go, open])
  return (
    <div ref={rootRef}>
      <div data-message-id="m1"><div className="sai-msg"><div className="sai-prose">前一則有一句重點</div></div></div>
      <div data-message-id="m2">被引用的回答</div>
    </div>
  )
}

it('scrolls to the answer and outlines it, then lets the outline go', async () => {
  const openThread = vi.fn(async () => true)
  let open: OpenAnswer = () => undefined
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<OpenAnswerProvider openThread={openThread}><Thread go={(f) => { open = f }} /></OpenAnswerProvider>)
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

it('moves the outline when a second answer opens before the first one fades', async () => {
  let open: OpenAnswer = () => undefined
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<OpenAnswerProvider openThread={async () => true}><Thread go={(f) => { open = f }} /></OpenAnswerProvider>) })
  host.querySelectorAll<HTMLElement>('[data-message-id]').forEach((el) => { el.scrollIntoView = vi.fn() })
  const outlined = () => [...host.querySelectorAll('.is-focus')].map((el) => el.getAttribute('data-message-id'))
  vi.useFakeTimers()
  await act(async () => { open('t1', 'm2') })
  await act(async () => { await vi.advanceTimersByTimeAsync(200) })
  expect(outlined()).toEqual(['m2'])
  await act(async () => { open('t1', 'm1') })
  await act(async () => { await vi.advanceTimersByTimeAsync(200) })
  expect(outlined()).toEqual(['m1'])
  await act(async () => { await vi.advanceTimersByTimeAsync(2500) })
  expect(outlined()).toEqual([])
  await act(async () => { root.unmount() })
  host.remove()
})

it('marks nothing when the conversation cannot be opened', async () => {
  let open: OpenAnswer = () => undefined
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<OpenAnswerProvider openThread={async () => false}><Thread go={(f) => { open = f }} /></OpenAnswerProvider>) })
  vi.useFakeTimers()
  await act(async () => { open('t1', 'm2') })
  await act(async () => { await vi.advanceTimersByTimeAsync(500) })
  expect(host.querySelector('.is-focus')).toBeNull()
  await act(async () => { root.unmount() })
  host.remove()
})
