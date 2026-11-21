/**
 * @vitest-environment happy-dom
 *
 * The ⌘ K dialog is built from shared controls and stays usable by keyboard: the focus starts in the field,
 * Tab reaches the close button and the rows' arrow keys pick, Enter opens, Esc closes. No model is called.
 */
import { act } from 'react'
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
    const Where = () => { here.path = useLocation().pathname; return null }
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

    // Arrows move the active row (clamped at both ends) and aria-activedescendant follows.
    expect(selected()).toBe(0)
    await key(input, 'ArrowDown')
    expect(selected()).toBe(1)
    expect(input.getAttribute('aria-activedescendant')).toBe('sai-search-hit-1')
    await key(input, 'ArrowUp')
    expect(selected()).toBe(0)
    await key(input, 'ArrowUp')
    expect(selected()).toBe(0)

    // Tab wraps both ways: last row to the field, field (shift) to the last row.
    const last = rows[rows.length - 1]
    last.focus()
    await key(last, 'Tab')
    expect(document.activeElement).toBe(input)
    await key(input, 'Tab', { shiftKey: true })
    expect(document.activeElement).toBe(last)
    // Forward order inside the dialog is field, close button, rows.
    const order = [...document.querySelectorAll<HTMLElement>('.sai-search input, .sai-search button')]
    expect(order.slice(0, 2)).toEqual([input, close])
    expect(order.slice(2)).toEqual([...rows])

    // Enter opens the active row: the second row is the docs page.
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
