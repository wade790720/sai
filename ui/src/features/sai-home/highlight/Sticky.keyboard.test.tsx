/**
 * @vitest-environment happy-dom
 *
 * The sticky note is built from shared controls only: every control is a native, focusable element
 * (Tab reaches it, Enter or Space presses it) and has an accessible name.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../../components/Toast'
import { HighlightProvider } from './HighlightStore'
import { StickyEditor } from './Sticky'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.unstubAllGlobals() })

it('names every control of the editor, keeps each in the Tab order and lets the buttons work', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline') }))
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const onCancel = vi.fn()
  const pending = { messageId: 'm1', start: 0, end: 2, quote: '重點', rect: new DOMRect(100, 200, 50, 20) }
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(
      <MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}>
        <StickyEditor pending={pending} anchor={async () => ({ kind: 'chat', thread_id: 't1', message_id: 'm1', start: 0, end: 2, quote_hash: 'h' })} onSaved={() => undefined} onCancel={onCancel} />
      </HighlightProvider></ToastProvider></MemoryRouter>,
    )
  })
  const controls = [...host.querySelectorAll<HTMLElement>('button, textarea, input')]
  expect(controls.length).toBeGreaterThanOrEqual(8)
  for (const c of controls) {
    expect(c.tabIndex, c.outerHTML).toBeGreaterThanOrEqual(0)
    expect((c.getAttribute('aria-label') || c.textContent || '').trim(), c.outerHTML).not.toBe('')
  }
  const radios = host.querySelectorAll<HTMLElement>('[role="radio"]')
  expect(radios).toHaveLength(4)
  await act(async () => { radios[1].click() })
  expect(radios[1].getAttribute('aria-checked')).toBe('true')
  expect(radios[0].getAttribute('aria-checked')).toBe('false')
  await act(async () => { host.querySelector<HTMLElement>('button.s-x')!.click() })
  expect(onCancel).toHaveBeenCalledTimes(1)
  await act(async () => { root.unmount() })
  host.remove()
})
