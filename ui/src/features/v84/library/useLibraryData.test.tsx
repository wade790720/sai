/**
 * @vitest-environment happy-dom
 */
import { act, useLayoutEffect } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import '../../../i18n'
import { useLibraryData, type LibraryStore } from './useLibraryData'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const REGION = { id: 'dom_a', name: '甲區' }
const SOURCE = { id: 'a', title: '筆記甲', source_kind: 'FILE', imported_at: '2026-11-01T00:00:00Z', active: true, citation_count: 0, primary_region: REGION, also_in: [], source_folder: '' }

const down = new Set<string>()
let unreadFiles: string[] = []
let store: LibraryStore
let root: Root
function Probe({ language }: { language: string }) {
  const lib = useLibraryData(language)
  useLayoutEffect(() => { store = lib })
  return null
}
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)) })
const draw = async (language = 'zh-TW') => { await act(async () => { root.render(<Probe language={language} />) }); await settle() }
const changed = async () => { await act(async () => { window.dispatchEvent(new Event('sai:library')) }); await settle() }

beforeEach(() => {
  down.clear()
  unreadFiles = []
  root = createRoot(document.createElement('div'))
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const { pathname } = new URL(String(input), 'http://sai.test')
    if ([...down].some((path) => pathname.endsWith(path))) throw new TypeError('Failed to fetch')
    if (pathname.endsWith('/v1/library')) return json({ groups: [{ region_id: REGION.id, name: REGION.name, count: 1, sources: [{ id: 'a', title: '筆記甲' }] }], unread_files: unreadFiles })
    if (pathname.endsWith('/v1/library/sources')) return json({ sources: [SOURCE] })
    if (pathname.endsWith('/v1/library/proposals')) return json({ proposals: [{ id: 'p1' }] })
    if (pathname.endsWith('/v1/essence')) return json({ essence: { summary: '甲的摘要' } })
    return json({})
  }))
})
afterEach(() => {
  act(() => root.unmount())
  vi.unstubAllGlobals()
})

it('a refresh whose reads fail keeps the regions, sources and proposals on screen and says it failed', async () => {
  await draw()
  expect(store.failed).toBe(false)
  for (const path of ['/v1/library', '/v1/library/sources', '/v1/library/proposals']) down.add(path)
  await changed()
  expect(store.failed).toBe(true)
  expect(store.tree?.regions.map((g) => g.region.id)).toEqual(['dom_a'])
  expect(store.sources?.map((s) => s.id)).toEqual(['a'])
  expect(store.proposals.map((p) => p.id)).toEqual(['p1'])

  down.clear()
  await changed()
  expect(store.failed).toBe(false)
})

it('reads the Library again by itself until the unreadable import record is readable', async () => {
  vi.useFakeTimers()
  try {
    unreadFiles = ['col_0123.json']
    await act(async () => { root.render(<Probe language="zh-TW" />); await vi.advanceTimersByTimeAsync(20) })
    expect(store.tree?.unreadFiles).toEqual(['col_0123.json'])
    unreadFiles = []
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000) })
    expect(store.tree?.unreadFiles).toBeUndefined()
    const reads = vi.mocked(fetch).mock.calls.length
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(vi.mocked(fetch).mock.calls.length).toBe(reads)
  } finally {
    vi.useRealTimers()
  }
})

it('a failed first read has no data to keep, so the screens can show the error', async () => {
  down.add('/v1/library')
  await draw()
  expect(store.tree).toBeNull()
  expect(store.failed).toBe(true)
})

it('a failed summary read keeps the summary of that language only', async () => {
  await draw()
  expect(store.essences.get('dom_a')?.summary).toBe('甲的摘要')
  down.add('/v1/essence')
  await changed()
  expect(store.essences.get('dom_a')?.summary).toBe('甲的摘要')
  await draw('en')
  expect(store.essences.has('dom_a')).toBe(false)
})

it('a source page that was opened keeps the name the source came with, for the citations of old answers', async () => {
  await draw()
  act(() => { store.notePage({ id: 'new', title: '新名', original_title: '舊名', primary_region: null }) })
  expect(store.source('new')).toEqual({ title: '新名', original_title: '舊名', primary_region: null })
})
