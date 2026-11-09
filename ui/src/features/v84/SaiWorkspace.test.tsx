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

describe('the star map reads the shelves', () => {
  it('draws the shelf, opens the topic source list, and shows a moved shelf after coming back', async () => {
    vi.stubEnv('DEV', false)
    let domains = [
      {
        domain: 'Sai', code: 10, count: 23,
        topics: [
          { topic: '商業策略', count: 3, code: 11 },
          { topic: '檢索', count: 2, code: 12 },
          { topic: '整體架構', count: 8, code: 13 },
          { topic: '開發流程', count: 8, code: 14 },
          { topic: '開發工具', count: 2, code: 15 },
        ],
      },
      { domain: '未分類', code: null, count: 1, topics: [{ topic: '雜', count: 1, code: null }] },
    ]
    const sources = [
      { id: 'a', title: '檢索筆記甲', code: '12.01', source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, domain: 'Sai', topic: '檢索' },
      { id: 'b', title: '檢索筆記乙', code: '12.02', source_kind: 'FILE', imported_at: '2026-11-02T00:00:00Z', active: true, citation_count: 0, domain: 'Sai', topic: '檢索' },
      { id: 'c', title: '不該成為節點', code: null, source_kind: 'FILE', imported_at: null, active: true, citation_count: 0, domain: '未分類', topic: '雜' },
    ]
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/library/sources')) return json({ sources })
      if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
      if (url.includes('/v1/essence')) return json({ ok: true, essence: null })
      if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ domains })
      if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], galaxies: [], totals: {}, growth_enabled: false, universe: { galaxies: [] } })
      if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
      if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
      if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
      return json({})
    }))
    location.hash = '#/atlas'
    const { SaiWorkspace } = await import('./SaiWorkspace')
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter initialEntries={['/map']}><SaiWorkspace /></MemoryRouter>) })

    const waitFor = async (pred: () => boolean | Promise<boolean>) => {
      for (let i = 0; i < 100; i++) {
        if (await pred()) return
        await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
      }
      throw new Error(`timed out: ${(host.textContent ?? '').replace(/\s+/g, ' ').slice(0, 180)}`)
    }
    await waitFor(() => (host.textContent ?? '').includes('23 份來源'))
    const mapText = host.querySelector('#map')?.textContent ?? ''
    expect(mapText).toContain('Sai')
    expect(mapText).toContain('23 份來源')
    expect(mapText).not.toContain('未分類')
    expect(mapText).not.toContain('檢索筆記甲')
    expect(mapText).not.toContain('不該成為節點')
    expect(host.textContent).not.toContain('這裡還沒有知識')
    expect(host.textContent).not.toContain('星圖上還沒有區域')

    await waitFor(async () => {
      const node = Array.from(host.querySelectorAll('#map .dist')).find((el) => el.querySelector('.dl')?.textContent === 'Sai')
      await act(async () => { node?.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
      return (host.querySelector('#mapside')?.textContent ?? '').includes('還沒提煉')
    })
    const side = host.querySelector('#mapside')?.textContent ?? ''
    expect(side).toContain('商業策略')
    expect(side).toContain('3 份來源')
    expect(side).toContain('檢索')
    expect(side.match(/還沒提煉/g)?.length).toBe(5)

    const row = Array.from(host.querySelectorAll('#mapside [data-t]')).find((el) => el.textContent?.includes('檢索'))
    await act(async () => { (row as HTMLElement).click() })
    await waitFor(() => (host.textContent ?? '').includes('檢索筆記甲'))
    expect(host.textContent).toContain('檢索筆記乙')
    expect(host.querySelector('[data-testid="v85-lib-shelf-page"]')?.textContent).toContain('2 份來源')

    domains = [{ domain: '新領域', code: 20, count: 4, topics: [{ topic: '新主題', count: 4, code: 21 }] }]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await waitFor(() => !!host.querySelector('#bMap'))
    await act(async () => { host.querySelector<HTMLElement>('#bMap')?.click() })
    await waitFor(() => (host.querySelector('#map')?.textContent ?? '').includes('新領域'))
    expect(host.querySelector('#map')?.textContent).toContain('4 份來源')
    expect(host.querySelector('#map')?.textContent).not.toContain('商業策略')

    await act(async () => { root.unmount() })
    host.remove()
  }, 30_000)
})
