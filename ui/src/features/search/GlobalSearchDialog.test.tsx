/**
 * @vitest-environment happy-dom
 *
 * The ⌘ K dialog is built from shared controls and stays usable by keyboard: the focus starts in the field,
 * Tab reaches the close button and the rows' arrow keys pick, Enter opens, Esc closes. No model is called.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import '../../i18n'
import { GlobalSearchDialog } from './GlobalSearchDialog'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe('GlobalSearchDialog keyboard', () => {
  it('keeps the focus in the field, names the close button, and opens a row with Enter', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) })))
    const onClose = vi.fn()
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><GlobalSearchDialog onClose={onClose} /></MemoryRouter>) })

    const input = document.querySelector<HTMLInputElement>('.sai-search input')!
    expect(document.activeElement).toBe(input)
    const close = document.querySelector<HTMLButtonElement>('.sai-search__top button')!
    expect(close.getAttribute('aria-label')).toBeTruthy()
    expect(close.className).toContain('d-btn')
    const rows = document.querySelectorAll('#sai-search-results button')
    expect(rows.length).toBeGreaterThan(0)
    expect(rows[0].className).toContain('sai-row')

    // Tab from the last row wraps to the field.
    const last = rows[rows.length - 1] as HTMLButtonElement
    last.focus()
    await act(async () => { last.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true })) })
    expect(document.activeElement).toBe(input)

    await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
    expect(onClose).toHaveBeenCalledTimes(1)
    await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(onClose).toHaveBeenCalledTimes(2)
    await act(async () => { root.unmount() })
    host.remove()
  })
})
