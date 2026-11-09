/**
 * @vitest-environment happy-dom
 *
 * A production build never shows demo content: no switch, no demo classes, and a saved 'on' changes nothing.
 * fetch is stubbed with an empty SAI_ROOT; no model is called.
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })

function emptyRoot(together: unknown = { since: null, today: '2026-11-09', conversations: 0 }) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/v1/workspace/together')) return together === 'fail' ? { ok: false, status: 500, json: async () => ({ ok: false }) } : json({ ok: true, ...(together as object) })
    if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], galaxies: [], totals: {}, growth_enabled: false })
    if (url.endsWith('/v1/library')) return json({ domains: [] })
    if (url.includes('/v1/library/sources')) return json({ sources: [] })
    if (url.includes('/v1/providers')) return json({ providers: [] })
    if (url.includes('/v1/activity')) return json({ days: [] })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/daily')) return json({ plan: null, review: null })
    if (url.includes('/v1/conversations')) return json({ threads: [] })
    return json({})
  }))
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

describe('SaiWorkspace in a production build', () => {
  it('has no 「顯示 MOCK」 switch and ignores a saved on', async () => {
    vi.stubEnv('DEV', false)
    localStorage.setItem('sai.v84.showmock', 'on')
    localStorage.setItem('sai.v84.mock', 'on')
    emptyRoot()
    const { SaiWorkspace } = await import('./SaiWorkspace')
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })

    const ws = host.querySelector('.v84-workspace')
    expect(ws, 'workspace drawn').not.toBeNull()
    expect(host.querySelector('#bMock')).toBeNull()
    expect(host.querySelector('[data-dev-only]')).toBeNull()
    expect(host.querySelector('.showmock')).toBeNull()
    // One import link on an empty library, not one per empty section.
    expect(host.querySelectorAll('#doc [data-go="doc:lib"]')).toHaveLength(1)

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)

  it.each([
    ['a real start date', { since: '2026-08-09', today: '2026-11-09', conversations: 37 }, '我們一起走了 3 個月', '37 則對話'],
    ['no record yet', { since: null, today: '2026-11-09', conversations: 0 }, null, null],
    ['a failed read', 'fail', null, null],
  ])('sidebar time together with %s', async (_name, together, text, title) => {
    vi.stubEnv('DEV', false)
    emptyRoot(together)
    const { SaiWorkspace } = await import('./SaiWorkspace')
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })

    const since = host.querySelector<HTMLElement>('.since')
    expect(since).not.toBeNull()
    expect(since!.hidden).toBe(text === null)
    expect(since!.textContent).toBe(text ?? '')
    expect(since!.title).toBe(title ?? '')
    expect(since!.hasAttribute('data-mock')).toBe(false)

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})
