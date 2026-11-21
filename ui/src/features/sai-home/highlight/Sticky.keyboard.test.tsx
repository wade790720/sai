/**
 * @vitest-environment happy-dom
 *
 * The sticky note is built from shared controls only. Tab moves the focus through every control in
 * order, each control has a name that is not a bare symbol, and Enter or Space presses it.
 * No user-event package is installed, so `tab()` walks the same order a browser does
 * (document order, tabindex >= 0, not disabled) and `press()` does what a browser does on a key.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../../components/Toast'
import { HighlightProvider } from './HighlightStore'
import type { Excerpt } from '../../../lib/runtimeApi'
import i18n from '../../../i18n'
import { StickyEditor, StickyView } from './Sticky'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => { vi.unstubAllGlobals() })

const FOCUSABLE = 'button, input, textarea, select, a[href], [tabindex]'

/** A real Tab: the next enabled control in document order after the focused one (Shift: the previous one). */
function tab(host: HTMLElement, shift = false) {
  const order = [...host.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((e) => e.tabIndex >= 0 && !(e as HTMLButtonElement).disabled)
  const at = order.indexOf(document.activeElement as HTMLElement)
  const next = order[at < 0 ? (shift ? order.length - 1 : 0) : at + (shift ? -1 : 1)]
  next?.focus()
  return next
}

/** What a browser does with a key on a focused button: Enter clicks on keydown, Space on keyup. */
async function press(el: HTMLElement, key: 'Enter' | ' ') {
  await act(async () => {
    const down = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
    el.dispatchEvent(down)
    if (key === 'Enter' && !down.defaultPrevented) el.click()
    const up = new KeyboardEvent('keyup', { key, bubbles: true, cancelable: true })
    el.dispatchEvent(up)
    if (key === ' ' && !up.defaultPrevented) el.click()
  })
}

/** The name a screen reader gives the control: aria-label, else visible text that holds a letter or digit (not just "×"). */
function nameOf(el: HTMLElement) {
  const labelled = el.getAttribute('aria-labelledby')?.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? '').join(' ')
  const text = el.matches('input, textarea') ? '' : el.textContent ?? ''
  return (el.getAttribute('aria-label') || labelled || text).trim()
}
const hasName = (el: HTMLElement) => /[\p{L}\p{N}]/u.test(nameOf(el))

it('Tab reaches every control, each has a real name, and Enter and Space press the buttons', async () => {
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
  // Real Tab, once per control: the focus visits each of them, in document order.
  ;(document.activeElement as HTMLElement | null)?.blur()
  const visited: Element[] = []
  for (let i = 0; i < controls.length; i++) visited.push(tab(host)!)
  expect(visited).toEqual(controls.filter((c) => !(c as HTMLButtonElement).disabled))
  for (const c of controls) expect(hasName(c), `no name: ${c.outerHTML}`).toBe(true)
  // Enter and Space on a focused intent button choose it.
  const radios = [...host.querySelectorAll<HTMLElement>('[role="radio"]')]
  expect(radios).toHaveLength(4)
  radios[1].focus()
  await press(radios[1], 'Enter')
  expect(radios[1].getAttribute('aria-checked')).toBe('true')
  radios[2].focus()
  await press(radios[2], ' ')
  expect(radios[2].getAttribute('aria-checked')).toBe('true')
  expect(radios[1].getAttribute('aria-checked')).toBe('false')
  // Enter on the close button cancels.
  const close = host.querySelector<HTMLElement>('button.s-x')!
  close.focus()
  await press(close, 'Enter')
  expect(onCancel).toHaveBeenCalledTimes(1)
  await act(async () => { root.unmount() })
  host.remove()
})

it('the name check fails for an icon button that lost its label', () => {
  const bare = document.createElement('button')
  bare.textContent = '×'
  expect(hasName(bare)).toBe(false)
  bare.setAttribute('aria-label', 'Close')
  expect(hasName(bare)).toBe(true)
})

const saved = {
  id: 'ex1', quote: '重點', note: 'n', intent: 'INSIGHT', quote_origin: 'SAI_REPLY', source_state: 'AVAILABLE',
  anchor: { kind: 'chat', thread_id: 't1', message_id: 'm1', start: 0, end: 2, quote_hash: 'h' },
  filing: { concept_ref: null, status: null, origin: null },
  links: [{ excerpt_id: 'ex2', status: 'CANDIDATE', quote: '另一個重點' }],
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', revision: 3, status: 'ACTIVE',
} as Excerpt

it('a saved highlight: its icon buttons are named, and Enter and Esc drive delete, cancel and the concept picker', async () => {
  const calls: string[] = []
  const patches: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${url}`)
    if (init?.method === 'PATCH') patches.push(JSON.parse(String(init.body)))
    const body = url.endsWith('/v1/universe')
      ? { ok: true, candidates: [{ id: 'k1', kind: 'CONCEPT', status: 'CONFIRMED', title: 'Alpha', created_at: '2026-01-01T00:00:00Z', payload: {} }] }
      : { ok: true, items: [], excerpt: { ...saved, filing: { concept_ref: 'k1', status: null, origin: null }, revision: 4 } }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  }))
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const onClose = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(
      <MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}>
        <StickyView ex={saved} rect={new DOMRect(100, 200, 50, 20)} onClose={onClose} />
      </HighlightProvider></ToastProvider></MemoryRouter>,
    )
  })
  const text = (t: string) => [...host.querySelectorAll<HTMLElement>('button')].find((b) => b.textContent === t)!
  const t = (k: string) => i18n.t(`saiHighlight:${k}`)
  const type = async (el: Element, key: string) =>
    act(async () => { el.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })) })

  // The icon buttons show only "×"; their name is the label.
  const close = host.querySelector<HTMLElement>('button.s-close')!
  const unlink = host.querySelector<HTMLElement>('.v-grounded button.x')!
  expect(close.textContent).toBe('×')
  expect(nameOf(close)).toBe(t('inspector.close'))
  expect(unlink.textContent).toBe('×')
  expect(nameOf(unlink)).toBe(t('links.remove'))
  // Delete asks first; Enter on Cancel goes back without deleting.
  await press(text(t('inspector.deleteHighlight')), 'Enter')
  expect(host.textContent).toContain(t('inspector.deleteAsk'))
  await press(text(t('editor.cancel')), 'Enter')
  expect(host.textContent).not.toContain(t('inspector.deleteAsk'))
  expect(calls.some((c) => c.startsWith('DELETE'))).toBe(false)
  // Enter on the red Delete button deletes with the revision the person saw.
  await press(text(t('inspector.deleteHighlight')), 'Enter')
  await press(text(t('inspector.delete')), 'Enter')
  expect(calls.filter((c) => c.startsWith('DELETE ')).map((c) => c.replace(/^DELETE \S*?(?=\/v1)/, ''))).toEqual(['/v1/highlights/ex1?expected_revision=3'])
  // The concept picker: Enter opens it, Esc closes only the picker, ArrowDown then Enter on a concept row files the highlight.
  const trigger = host.querySelector<HTMLElement>('.p-trigger')!
  await press(trigger, 'Enter')
  const search = host.querySelector<HTMLInputElement>('.p-search')!
  expect(search).toBeTruthy()
  await type(search, 'Escape')
  expect(host.querySelector('.p-search')).toBeNull()
  expect(document.activeElement).toBe(trigger)
  expect(onClose).not.toHaveBeenCalled()
  await press(trigger, 'Enter')
  await type(host.querySelector('.p-search')!, 'ArrowDown')
  await type(host.querySelector('.p-search')!, 'Enter')
  expect(host.querySelector('.p-search')).toBeNull()
  expect(patches).toEqual([{ expected_revision: 3, filing_ref: 'k1' }])
  // Esc on the note closes it.
  await type(host.querySelector('[role="dialog"]')!, 'Escape')
  expect(onClose).toHaveBeenCalledTimes(1)
  await act(async () => { root.unmount() })
  host.remove()
})
