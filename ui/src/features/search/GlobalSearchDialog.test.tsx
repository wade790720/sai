/**
 * @vitest-environment happy-dom
 */
import { act, useLayoutEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { GlobalSearchDialog } from './GlobalSearchDialog'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe('GlobalSearchDialog keyboard', () => {
  it('names the close button, moves with arrows, opens the active row, and traps Tab both ways', async () => {
    // Empty query lists the two Page rows (home, docs; docs exists in a dev build, which vitest is).
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) })))
    const onClose = vi.fn()
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    const here = { path: '' }
    const Where = () => {
      const { pathname } = useLocation()
      useLayoutEffect(() => { here.path = pathname })
      return null
    }
    await act(async () => { root.render(<MemoryRouter><Where /><GlobalSearchDialog onClose={onClose} /></MemoryRouter>) })

    const key = async (target: Element, k: string, init: KeyboardEventInit = {}) =>
      act(async () => { target.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, ...init })) })
    const input = document.querySelector<HTMLInputElement>('.sai-search input')!
    expect(document.activeElement).toBe(input)
    const close = document.querySelector<HTMLButtonElement>('.sai-search__top button')!
    // The name holds the visible word "Esc", so a voice user who says it reaches the button.
    expect(close.getAttribute('aria-label')).toBe(`${i18n.t('common:actions.close')} Esc`)
    expect(close.textContent).toBe('Esc')
    expect(close.className).toContain('d-btn')
    const rows = document.querySelectorAll<HTMLButtonElement>('#sai-search-results button')
    expect(rows.length).toBeGreaterThan(1)
    expect(rows[0].className).toContain('sai-row')
    const options = () => [...document.querySelectorAll('#sai-search-results [role=option]')]
    const selected = () => options().findIndex((o) => o.getAttribute('aria-selected') === 'true')

    const shown = vi.spyOn(Element.prototype, 'scrollIntoView')
    expect(selected()).toBe(0)
    await key(input, 'ArrowDown')
    expect(selected()).toBe(1)
    expect(shown.mock.contexts, 'a long list follows the arrow keys').toEqual([options()[1]])
    shown.mockRestore()
    expect(input.getAttribute('aria-activedescendant')).toBe('sai-search-hit-1')
    await key(input, 'ArrowUp')
    expect(selected()).toBe(0)
    await key(input, 'ArrowUp')
    expect(selected()).toBe(0)

    const last = rows[rows.length - 1]
    last.focus()
    await key(last, 'Tab')
    expect(document.activeElement).toBe(input)
    await key(input, 'Tab', { shiftKey: true })
    expect(document.activeElement).toBe(last)
    const order = [...document.querySelectorAll<HTMLElement>('.sai-search input, .sai-search button')]
    expect(order.slice(0, 2)).toEqual([input, close])
    expect(order.slice(2)).toEqual([...rows])

    await key(input, 'ArrowDown')
    await key(input, 'Enter')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(here.path).toBe('/docs')
    await key(input, 'Escape')
    expect(onClose).toHaveBeenCalledTimes(2)
    await act(async () => { root.unmount() })
    host.remove()
  })
})

describe('GlobalSearchDialog 提案 results', () => {
  const candidates = [
    { id: 'c1', kind: 'CONCEPT', status: 'CANDIDATE', title: '八角框架', created_at: '', payload: { canonical_name: '八角框架', id: 'concept.c1' } },
    { id: 'c3', kind: 'CONCEPT', status: 'CANDIDATE', title: '八角延伸', created_at: '', payload: { canonical_name: '八角延伸' } },
    { id: 'r1', kind: 'RELATION', status: 'CANDIDATE', title: 'r1', created_at: '', payload: { source_ref: 'concept.c1', target_ref: 'c3' } },
    { id: 'c2', kind: 'CONCEPT', status: 'MERGED', title: '八角舊名', created_at: '', payload: { canonical_name: '八角舊名' } },
    { id: 'r2', kind: 'RELATION', status: 'CANDIDATE', title: 'r2', created_at: '', payload: { source_ref: 'concept.c1', target_ref: 'concept.八角不在' } },
  ]

  const open = async (search: Promise<unknown> = Promise.resolve({})) => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
      ok: true, status: 200, json: async () => (String(url).includes('/v1/universe') ? { candidates } : String(url).includes('/v1/knowledge/search') ? search : String(url).includes('/v1/library/sources') ? { sources: [{ id: 'src/1', title: '八角筆記' }, { id: 'src/2', title: '八角課', source_folder: '一月' }, { id: 'src/3', title: '八角課', source_folder: '二月' }] } : {}),
    })))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    const here = { at: '' }
    const Where = () => {
      const { pathname, search } = useLocation()
      useLayoutEffect(() => { here.at = pathname + search })
      return null
    }
    await act(async () => { root.render(<MemoryRouter><Where /><GlobalSearchDialog onClose={() => undefined} /></MemoryRouter>) })
    const input = document.querySelector<HTMLInputElement>('.sai-search input')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '八角')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    const proposals = () => [...document.querySelectorAll<HTMLButtonElement>('#sai-search-results button')]
      .map((b) => b.getAttribute('aria-label') ?? '').filter((l) => l.startsWith('提案 · '))
    const done = async () => { await act(async () => { root.unmount() }); host.remove() }
    return { input, here, proposals, done }
  }

  it('lists only proposals a screen shows', async () => {
    const s = await open()
    expect(s.proposals()).toEqual(['提案 · 八角框架', '提案 · 八角延伸', '提案 · 八角框架與八角延伸的關聯'])
    await s.done()
  })

  it('finds a source by its title and opens it', async () => {
    const s = await open()
    await act(async () => { document.querySelector<HTMLButtonElement>('[aria-label="來源 · 八角筆記"]')!.click() })
    expect(new URLSearchParams(s.here.at.split('?')[1]).get('go')).toBe('src:src%2F1')
    await s.done()
  })

  it('tells two sources of one title apart, on the screen and in the name of the row', async () => {
    const s = await open()
    const rows = [...document.querySelectorAll('#sai-search-results button')].filter((b) => b.textContent?.startsWith('八角課'))
    expect(rows.map((b) => b.getAttribute('aria-label'))).toEqual(['來源 · 八角課 · 一月', '來源 · 八角課 · 二月'])
    expect(rows.map((b) => b.querySelector('small')?.textContent)).toEqual(['一月', '二月'])
    await s.done()
  })

  it('opens a concept on its page by Enter and a link on the star map by click', async () => {
    const s = await open()
    const rows = [...document.querySelectorAll<HTMLButtonElement>('#sai-search-results button')]
    const first = rows.findIndex((b) => b.getAttribute('aria-label') === '提案 · 八角框架')
    for (let i = 0; i < first; i++) {
      await act(async () => { s.input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
    }
    await act(async () => { s.input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
    expect(decodeURIComponent(s.here.at)).toMatch(/\?go=concept:c1$/)
    await act(async () => { rows.find((b) => b.getAttribute('aria-label') === '提案 · 八角框架與八角延伸的關聯')!.click() })
    expect(decodeURIComponent(s.here.at)).toMatch(/\?go=link:r1$/)
    await s.done()
  })

  it('keeps the picked row when 概念 results arrive later and push the rows down', async () => {
    let answer: (body: unknown) => void = () => undefined
    const s = await open(new Promise((resolve) => { answer = resolve }))
    await act(async () => { await new Promise((r) => setTimeout(r, 250)) })
    const labels = () => [...document.querySelectorAll<HTMLButtonElement>('#sai-search-results button')].map((b) => b.getAttribute('aria-label'))
    const first = labels().indexOf('提案 · 八角框架')
    for (let i = 0; i < first; i++) {
      await act(async () => { s.input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
    }
    await act(async () => { answer({ ok: true, items: [{ type: 'CONCEPT', scope_id: 's', bundle_id: 'b', object_id: 'concept.c9', title: '八角其他' }] }) })
    expect(labels().indexOf('提案 · 八角框架'), 'the 概念 row landed above it').toBe(first + 1)
    const picked = document.querySelector('#sai-search-results button[aria-selected="true"]')
    expect(picked?.getAttribute('aria-label')).toBe('提案 · 八角框架')
    await act(async () => { s.input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
    expect(decodeURIComponent(s.here.at)).toMatch(/\?go=concept:c1$/)
    await s.done()
  })
})
