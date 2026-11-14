/**
 * @vitest-environment happy-dom
 *
 * The sidebar timeline shows the change log. Real rows show whatever 「顯示 MOCK」 says, and the demo timeline is gone.
 */
import { zhText } from './zhText.testing'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { ChangeRow } from '../../../lib/runtimeApi'
import { resolveChanges, type TimelineLookup } from '../timeline'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'

const DAY = 86_400_000
const row = (id: string, kind: string, over: Partial<ChangeRow> = {}, ago = 0): ChangeRow => ({
  id, at: new Date(Date.now() - ago).toISOString(), kind, subject_id: id, subject_kind: 'x', summary: `English ${id}`, refs: [], ...over,
})

const look: TimelineLookup = {
  concept: (id) => ({ name: `概念 ${id}`, go: null }),
  domain: (id) => ({ name: `區域 ${id}`, go: `district:${id}` }),
  source: (id) => (id.startsWith('s') ? { name: `來源 ${id}`, go: `src:${id}` } : undefined),
}

const adapter = (over: Partial<ReplicaAdapter> = {}): ReplicaAdapter => ({
  mock: false, dev: true, text: zhText, dateline: '', greeting: '', todayHTML: '', letter: () => ({ props: '', html: '' }),
  domains: [], links: [], unknowns: [], districts: null, setAutomation: async () => undefined, history: null,
  concept: () => undefined, threads: () => [], openChat: () => undefined, send: () => undefined, search: () => undefined,
  openPanel: () => undefined, startTour: () => undefined, onView: () => undefined, onTheme: () => undefined,
  weekly: { load: () => Promise.reject(new Error('not used')), write: () => Promise.reject(new Error('not used')) },
  library: { mount: () => undefined, crumbs: () => [], palette: () => [], staged: () => 0, proposals: () => 0, reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null }) },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: {
    load: () => Promise.resolve([]),
    resolve: (rows) => resolveChanges(rows, look),
    text: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key),
    lang: () => 'zh-TW',
  },
  ...over,
})

let root: HTMLElement
let handle: ReplicaHandle | null = null
function start(over: Partial<ReplicaAdapter> = {}) {
  root = document.createElement('div')
  root.innerHTML = MARKUP
  document.body.append(root)
  handle = startReplica(root, adapter(over))
}
const settle = () => new Promise((r) => setTimeout(r, 30))
const tl = () => root.querySelector('#tl') as HTMLElement
const entries = () => Array.from(tl().querySelectorAll('.te'))

beforeEach(() => { location.hash = ''; history.replaceState(null, '', '/'); localStorage.clear() })
afterEach(() => { handle?.destroy(); handle = null; root?.remove() })

describe('resolveChanges', () => {
  it('names and links what the screen holds, and leaves the rest as plain text', () => {
    const items = resolveChanges([
      row('c1', 'concept_created'), row('d1', 'domain_accepted'), row('s1', 'source_imported'), row('x9', 'source_imported'),
      row('p1', 'personal_context_changed', { summary: 'Added goal: 秘密' }), row('k1', 'claim_changed'),
    ], look)
    expect(items.map((i) => [i.name, i.go])).toEqual([
      ['概念 c1', null], ['區域 d1', 'district:d1'], ['來源 s1', 'src:s1'], [null, null], [null, 'doc:self'], [null, null],
    ])
  })

  it('never uses the English summary as a name', () => {
    expect(resolveChanges([row('c1', 'concept_created', { summary: 'New concept: 祕密' })], { ...look, concept: () => undefined })[0].name).toBeNull()
  })

  it('keeps a rejected proposal nameless on every row, even rows that came before the rejection', () => {
    const items = resolveChanges([
      row('a', 'concept_created', { subject_id: 'c1' }), row('b', 'concept_rejected', { subject_id: 'c1' }),
      row('c', 'domain_created', { subject_id: 'd1' }), row('d', 'domain_rejected', { subject_id: 'd1' }),
      row('e', 'concept_created', { subject_id: 'c2' }),
    ], look)
    expect(items.map((i) => i.name)).toEqual([null, null, null, null, '概念 c2'])
    expect(items.every((i) => i.name !== null || i.go === null)).toBe(true)
  })

  it('links an activation to the first of its sources the library holds', () => {
    const [item] = resolveChanges([row('a', 'source_activated', { refs: ['run:1', 'x2', 's7', 's8'] })], look)
    expect(item).toMatchObject({ name: null, go: 'src:s7' })
  })
})

describe('the sidebar timeline', () => {
  it('shows real changes newest first, grouped by local day, with the same kind words as the weekly review', async () => {
    start({ timeline: { ...adapter().timeline, load: () => Promise.resolve([row('s1', 'source_imported', {}, DAY), row('c1', 'concept_accepted', {}, 0), row('c2', 'concept_created', {}, 0)]) } })
    await settle()
    expect(Array.from(tl().querySelectorAll('h4')).map((h) => h.textContent)).toEqual(['today', 'yesterday'])
    expect(entries().map((e) => e.querySelector('p')!.textContent)).toEqual(['提出概念 「概念 c2」', '採納概念 「概念 c1」', '匯入來源 「來源 s1」'])
    expect(tl().textContent).not.toContain('English')
  })

  it('is the same with 「顯示 MOCK」 on or off, and carries no demo content or mark', async () => {
    const rows = () => Promise.resolve([row('c1', 'concept_created')])
    for (const mock of [false, true]) {
      start({ mock, timeline: { ...adapter().timeline, load: rows } })
      await settle()
      expect(tl().hasAttribute('data-mock')).toBe(false)
      expect(tl().querySelector('[data-mock]')).toBeNull()
      expect(tl().textContent).toContain('提出概念')
      for (const word of ['半馬', 'SPEC.yaml', '測試隔離', '我們第一次見面', '讀了 3 份']) expect(tl().textContent).not.toContain(word)
      handle?.destroy(); root.remove()
    }
  })

  it('shows a real empty state with one next step', async () => {
    start()
    await settle()
    expect(entries()).toHaveLength(0)
    expect(tl().textContent).toContain('empty')
    expect(tl().querySelector('a[data-go="doc:lib"]')?.textContent).toBe('emptyNext')
  })

  it('shows older changes when the last 30 days have none, and asks for them only once', async () => {
    const loads: string[] = []
    start({ timeline: { ...adapter().timeline, load: (part) => { loads.push(part); return Promise.resolve(part === 'recent' ? [] : [row('o1', 'concept_created', {}, 40 * DAY)]) } } })
    await settle()
    expect(loads).toEqual(['recent', 'older'])
    expect(entries()).toHaveLength(1)
    expect(tl().textContent).not.toContain('empty')
  })

  it('does not claim there are no changes when only the older rows could not be read', async () => {
    let ok = false
    start({ timeline: { ...adapter().timeline, load: (part) => (part === 'recent' ? Promise.resolve([]) : ok ? Promise.resolve([row('o1', 'concept_created', {}, 40 * DAY)]) : Promise.reject(new Error('runtime HTTP 502'))) } })
    await settle()
    expect(tl().textContent).toContain('olderFailed')
    expect(tl().textContent).not.toContain('empty')
    ok = true
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(1)
  })

  it('shows a failure with a retry, and the retry loads the rows', async () => {
    let ok = false
    start({ timeline: { ...adapter().timeline, load: () => (ok ? Promise.resolve([row('c1', 'concept_created')]) : Promise.reject(new Error('runtime HTTP 502'))) } })
    await settle()
    expect(tl().textContent).toContain('failed')
    expect(entries()).toHaveLength(0)
    ok = true
    tl().querySelector<HTMLElement>('[data-tl-retry]')!.click()
    await settle()
    expect(entries()).toHaveLength(1)
    expect(tl().textContent).not.toContain('failed')
  })

  it('sends a click on a linked change to its screen and leaves an unlinked change as text', async () => {
    start({
      timeline: { ...adapter().timeline, load: () => Promise.resolve([row('k1', 'claim_changed'), row('p1', 'personal_context_changed')]) },
    })
    await settle()
    const [linked, plain] = entries()
    expect(linked.getAttribute('data-go')).toBe('doc:self')
    expect(linked.classList.contains('go')).toBe(true)
    expect(plain.hasAttribute('data-go')).toBe(false)
    expect(plain.classList.contains('go')).toBe(false)
  })

  it('opens the screen a change links to', async () => {
    start({ timeline: { ...adapter().timeline, load: () => Promise.resolve([row('p1', 'personal_context_changed')]) } })
    await settle()
    entries()[0].dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 900))
    expect(root.querySelector('#v84self')).not.toBeNull()
    expect(entries()[0].classList.contains('cur')).toBe(true)
  })

  it('opens the star-map domain a change links to', async () => {
    start({
      domains: [{ id: 'd1', label: '區域一', count: 2, concepts: [] }],
      timeline: { ...adapter().timeline, load: () => Promise.resolve([row('d1', 'domain_accepted')]) },
    })
    await settle()
    expect(entries()[0].getAttribute('data-go')).toBe('district:r_0')
    entries()[0].dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 1500))
    expect(root.querySelector('#ctx')?.textContent).toContain('區域一')
  })

  it('leaves a change as plain text when its domain is gone', async () => {
    start({
      domains: [{ id: 'd1', label: '區域一', count: 2, concepts: [] }],
      timeline: { ...adapter().timeline, load: () => Promise.resolve([row('gone', 'domain_accepted')]) },
    })
    await settle()
    expect(entries()[0].hasAttribute('data-go')).toBe(false)
    expect(entries()[0].classList.contains('go')).toBe(false)
  })

  it('names a source once the library arrives after the first draw', async () => {
    let name = ''
    start({ timeline: { ...adapter().timeline, load: () => Promise.resolve([row('s1', 'source_imported')]), resolve: (rows) => resolveChanges(rows, { ...look, source: () => ({ name, go: 'src:s1' }) }) } })
    await settle()
    expect(entries()[0].querySelector('p')!.textContent).toBe('匯入來源')
    name = '晚到的標題'
    handle!.redrawTimeline()
    expect(entries()[0].querySelector('p')!.textContent).toContain('晚到的標題')
  })

  it('never shows a rejected proposal by name', async () => {
    start({
      timeline: {
        ...adapter().timeline,
        load: () => Promise.resolve([row('a', 'concept_created', { subject_id: 'c1' }, 2000), row('b', 'concept_rejected', { subject_id: 'c1' }, 1000)]),
      },
    })
    await settle()
    expect(tl().textContent).not.toContain('概念 c1')
    expect(entries().map((e) => e.querySelector('p')!.textContent)).toEqual(['拒絕概念', '提出概念'])
  })

  it('draws a long title inside its row', async () => {
    const name = '很長的標題'.repeat(40) + 'x'.repeat(120)
    start({ timeline: { ...adapter().timeline, load: () => Promise.resolve([row('s1', 'source_imported')]), resolve: (rows) => resolveChanges(rows, { ...look, source: () => ({ name, go: 'src:s1' }) }) } })
    await settle()
    expect(entries()[0].querySelector('p')!.textContent).toContain(name)
  })

  it('draws the newest 100 first, then the rest of the recent rows, then loads the older rows once', async () => {
    const loads: string[] = []
    const recent = Array.from({ length: 150 }, (_, i) => row(`r${i}`, 'concept_created', {}, (150 - i) * 1000))
    const older = Array.from({ length: 30 }, (_, i) => row(`o${i}`, 'concept_created', {}, 40 * DAY + i * 1000))
    start({ timeline: { ...adapter().timeline, load: (part) => { loads.push(part); return Promise.resolve(part === 'recent' ? recent : older) } } })
    await settle()
    expect(entries()).toHaveLength(100)
    expect(entries()[0].querySelector('p')!.textContent).toContain('概念 r149')
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(150)
    expect(loads).toEqual(['recent'])
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(180)
    expect(loads).toEqual(['recent', 'older'])
    expect(tl().querySelector('[data-tl-more]')).toBeNull()
    expect(tl().textContent).toContain('end')
    tl().dispatchEvent(new Event('scroll'))
    await settle()
    expect(loads).toEqual(['recent', 'older'])
  })

  it('keeps the rows it has when the older rows cannot be read, and tries again on request', async () => {
    let ok = false
    let asked = 0
    start({
      timeline: {
        ...adapter().timeline,
        load: (part) => {
          if (part === 'recent') return Promise.resolve([row('r1', 'concept_created')])
          asked += 1
          return ok ? Promise.resolve([row('o1', 'concept_created', {}, 40 * DAY)]) : Promise.reject(new Error('runtime HTTP 502'))
        },
      },
    })
    await settle()
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(1)
    expect(tl().textContent).toContain('olderFailed')
    tl().dispatchEvent(new Event('scroll'))
    await settle()
    expect(asked).toBe(1)
    ok = true
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(2)
  })

  it('shows a change once when the older rows overlap the recent rows', async () => {
    const same = row('c1', 'concept_created')
    start({ timeline: { ...adapter().timeline, load: (part) => Promise.resolve(part === 'recent' ? [same] : [same, row('o1', 'concept_created', {}, 40 * DAY)]) } })
    await settle()
    tl().querySelector<HTMLElement>('[data-tl-more]')!.click()
    await settle()
    expect(entries()).toHaveLength(2)
  })

  it('lists the sources that wait for a decision, and nothing else that is a demo', async () => {
    start({ library: { ...adapter().library, staged: () => 3 } })
    await settle()
    expect(tl().querySelectorAll('.pin')).toHaveLength(1)
    expect(tl().querySelector('.pin')?.getAttribute('data-go')).toBe('doc:intake')
    expect(tl().textContent).not.toContain('測試隔離')
  })
})
