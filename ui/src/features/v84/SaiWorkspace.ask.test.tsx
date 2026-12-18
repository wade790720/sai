/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import '../../i18n'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const SAI = { id: 'dom_sai', name: 'Sai' }
const source = (id: string, title: string) => ({ id, title, source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, primary_region: SAI, also_in: [], source_folder: '' })
const SOURCES = [source('memo', '策略備忘'), source('bench', '圖書館真模型基準')]

function libraryRoot(chats: Record<string, unknown>[]) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    if (url.endsWith('/v1/chat')) {
      chats.push(JSON.parse(String(init?.body)))
      return new Promise(() => undefined)
    }
    if (url.includes('/v1/library/sources')) return json({ sources: SOURCES })
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.endsWith('/v1/library/retrieval')) return { ok: false, status: 404, json: async () => ({ ok: false, error: 'not_available' }) }
    if (url.includes('/v1/claims?')) return json({ claims: [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.includes('/v1/essence')) return json({ ok: true, essence: null })
    if (url.endsWith('/v1/library') || url.includes('/v1/library?')) return json({ groups: [{ region_id: SAI.id, name: SAI.name, count: SOURCES.length, sources: SOURCES.map(({ id, title }) => ({ id, title })) }] })
    if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], totals: {}, growth_enabled: false, universe: {} })
    if (url.includes('/v1/world/graph')) return json({ ok: true, graph: { domains: [], placements: [], links: [] } })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/workspace/together')) return json({ ok: true, since: null, today: '2026-11-09', conversations: 0 })
    return json({})
  }))
}

async function until(pred: () => boolean) {
  for (let i = 0; i < 100; i++) {
    if (pred()) return
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
  }
  throw new Error('timed out')
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

it('a question asked on a source page goes out with that source as its subject, and the thread names it', async () => {
  vi.stubEnv('DEV', false)
  const chats: Record<string, unknown>[] = []
  libraryRoot(chats)
  location.hash = '#/library/source/memo'
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter initialEntries={['/']}><SaiWorkspace /></MemoryRouter>) })
  await until(() => host.querySelector('#ctx')?.textContent === '關於：策略備忘' && host.querySelector<HTMLElement>('.v84-workspace')?.dataset.map !== 'restarting')

  const cin = host.querySelector<HTMLInputElement>('#cin')!
  cin.value = '這份備忘最重要的三個結論是什麼？'
  await act(async () => { cin.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })) })
  await until(() => host.querySelector('.sai-msg__about')?.textContent === '關於：策略備忘')
  expect(chats).toHaveLength(1)
  expect(chats[0]).toMatchObject({ input: '這份備忘最重要的三個結論是什麼？', selected_context: { type: 'source', id: 'memo', label: '策略備忘', metadata: { source_ids: ['memo'] } } })

  await act(async () => { root.unmount() })
  host.remove()
}, 30_000)
