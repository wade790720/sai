/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../i18n'
import { SaiWorkspace } from './SaiWorkspace'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
const concept = { id: 'c1', kind: 'CONCEPT', status: 'CANDIDATE', title: 'c1', created_at: '2026-10-01T00:00:00Z', payload: { id: 'concept.c1' } }
const universe = (candidates: unknown[]) => ({ ok: true, candidates, galaxies: [], totals: {}, growth_enabled: false })
const shelfTree = { domains: [{ domain: '哲學', code: '100', count: 1, topics: [{ topic: '存在', code: '110', count: 1 }] }] }

function stubRuntime({ firstRun = false, concepts = () => [] as unknown[], tree = { domains: [] } as unknown } = {}) {
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    calls.push(url)
    if (url.includes('/v1/first-run')) return json({ ok: true, done: !firstRun || init?.method === 'POST', empty: firstRun, needed: firstRun && init?.method !== 'POST' })
    if (url.includes('/v1/universe')) return json(universe(concepts()))
    if (url.includes('/v1/library/sources')) return json({ sources: [] })
    if (url.includes('/v1/library/proposals')) return json({ proposals: [] })
    if (url.endsWith('/v1/library')) return json(tree)
    if (url.includes('/v1/essence')) return json({ essence: null })
    if (url.includes('/v1/activity')) return json({ days: [] })
    if (url.includes('/v1/letter/today')) return json({ ok: true, letter: { date: '2026-11-08', since: '', total: 0, counts: {}, status: 'empty', paragraphs: [], insight: null, questions: [], evidence: {} } })
    if (url.includes('/v1/daily')) return json({ plan: null, review: null })
    if (url.includes('/v1/conversations')) return json({ threads: [] })
    if (url.includes('/v1/providers')) return json({ providers: [] })
    return { ok: false, status: 404, json: async () => ({ ok: false }) }
  }))
  return calls
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 60)) })
const openingTransition = () => act(async () => { await new Promise((r) => setTimeout(r, 800)) })
const switchTo = async (locale: 'en' | 'zh-TW') => {
  await act(async () => { await setAppLocale(locale) })
  await settle()
}

let host: HTMLElement
let root: Root
async function open() {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
  await settle()
}

afterEach(async () => {
  await act(async () => { root.unmount() })
  host.remove()
  await setAppLocale('zh-TW')
  vi.unstubAllGlobals()
  localStorage.clear()
  location.hash = ''
})

const mapLabels = () => [...host.querySelectorAll('#map text.dl')].map((el) => el.textContent)
const CJK = /[㐀-鿿]/
const chineseIn = (root: Element | null | undefined) => [...(root?.querySelectorAll('*') ?? [])]
  .filter((el) => !el.closest('[data-mock]'))
  .flatMap((el) => [
    [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent ?? '').join(''),
    el.getAttribute('title') ?? '', el.getAttribute('aria-label') ?? '', el.getAttribute('placeholder') ?? '',
  ])
  .filter((text) => CJK.test(text))

describe('SaiWorkspace on a language switch', () => {
  it('reads no data again and keeps the drawn screen', async () => {
    const calls = stubRuntime()
    await open()
    const drawn = host.querySelector('.v84-workspace')?.firstElementChild
    expect(drawn, 'workspace drawn').toBeTruthy()
    const before = calls.length

    await switchTo('en')

    expect(calls.slice(before)).toEqual([])
    expect(drawn?.isConnected, 'the first drawn markup is still in the page').toBe(true)
  }, 30_000)

  it('keeps the settings panel open', async () => {
    stubRuntime()
    await open()
    await openingTransition()
    await act(async () => { host.querySelector<HTMLElement>('.v84r-realnav [data-panel="settings"]')?.click() })
    await settle()
    expect(host.querySelector('.v84r-panelwrap'), 'panel opened').not.toBeNull()

    await switchTo('en')

    expect(host.querySelector('.v84r-panelwrap'), 'panel still open').not.toBeNull()
  }, 30_000)

  it('renames the unplaced domain on the map to the new language', async () => {
    stubRuntime({ concepts: () => [concept] })
    await open()
    expect(mapLabels()).toEqual(['尚未歸入領域'])

    await switchTo('en')

    expect(mapLabels()).toEqual(['Unplaced'])
  }, 30_000)

  it('reads only the saved summaries again, in the new language', async () => {
    const calls = stubRuntime({ tree: shelfTree })
    await open()
    const before = calls.length

    await switchTo('en')

    const after = calls.slice(before)
    expect(after).toHaveLength(1)
    expect(after[0]).toContain('/v1/essence?')
    expect(after[0]).toContain('language=en')
  }, 30_000)

  it('still reloads and redraws when first run finishes', async () => {
    let concepts: unknown[] = []
    const calls = stubRuntime({ firstRun: true, concepts: () => concepts })
    await open()
    expect(mapLabels()).toEqual([])
    concepts = [concept]
    const reads = () => calls.filter((url) => url.includes('/v1/universe')).length
    const before = reads()

    await act(async () => { host.querySelector('.sn-set-modal')?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await settle()

    expect(reads()).toBe(before + 1)
    expect(mapLabels()).toEqual(['尚未歸入領域'])
  }, 30_000)

  it('repaints the interface text in place, with no Chinese left in English', async () => {
    const calls = stubRuntime()
    await open()
    const app = host.querySelector('#app')
    const docView = host.querySelector('#doc')
    expect(app?.textContent).toContain('今天')
    expect(host.querySelector('.youl')?.textContent).toBe('你')
    const before = calls.length

    await switchTo('en')

    expect(calls.slice(before)).toEqual([])
    expect(host.querySelector('#app'), 'the engine did not rebuild its markup').toBe(app)
    expect(host.querySelector('#doc')).toBe(docView)
    expect(host.querySelector('#bFind span')?.textContent).toBe('Search')
    expect(host.querySelector('#doc .greet')?.textContent).toMatch(/^Good (morning|afternoon|evening)\.$/)
    expect(host.querySelector('#cin')?.getAttribute('placeholder')).toBe('Say something to Sai…')
    expect(chineseIn(app)).toEqual([])

    await switchTo('zh-TW')

    expect(host.querySelector('#bFind span')?.textContent).toBe('搜尋')
    expect(host.querySelector('#doc .greet')?.textContent).toMatch(/^(早安|午安|晚安)。$/)
  }, 30_000)

  it('keeps an open search palette and its filter across a switch', async () => {
    stubRuntime()
    await open()
    await openingTransition()
    await act(async () => { host.querySelector('#app')?.dispatchEvent(new KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true })) })
    const input = host.querySelector<HTMLInputElement>('#palIn')!
    await act(async () => { input.value = 'Sai'; input.dispatchEvent(new Event('input', { bubbles: true })) })

    await switchTo('en')

    expect(host.querySelector('#app'), 'the workspace is still drawn').not.toBeNull()
    expect(host.querySelector('#pal')?.classList.contains('on'), 'palette still open').toBe(true)
    expect(input.value).toBe('Sai')
    expect([...host.querySelectorAll('#palList li')].map((li) => li.firstChild?.textContent)).toEqual(["Sai's view of you"])
  }, 30_000)

  it('repaints the today page while it is hidden behind the map, so the way back is in the new language', async () => {
    const calls = stubRuntime()
    await open()
    await openingTransition()
    await act(async () => { host.querySelector<HTMLElement>('#bMap')?.click() })
    await openingTransition()
    expect(host.querySelector('#doc .greet')?.textContent).toMatch(/^(早安|午安|晚安)。$/)
    const before = calls.length

    await switchTo('en')

    expect(calls.slice(before)).toEqual([])
    expect(host.querySelector('#doc .greet')?.textContent).toMatch(/^Good (morning|afternoon|evening)\.$/)
  }, 30_000)

  it('names the unplaced domain in the current language after a reload that follows a switch', async () => {
    let concepts: unknown[] = []
    stubRuntime({ firstRun: true, concepts: () => concepts })
    await open()
    await switchTo('en')
    concepts = [concept]

    await act(async () => { host.querySelector('.sn-set-modal')?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await settle()

    expect(mapLabels()).toEqual(['Unplaced'])
  }, 30_000)
})
