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

function emptyRoot() {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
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
})
