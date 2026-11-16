/**
 * @vitest-environment happy-dom
 *
 * The + control on the star map enters the same concept node a click opens.
 */
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { WeeklyReview } from '../../../lib/runtimeApi'
import type { ReplicaAdapter, ReplicaHandle } from './engine'
import { startReplica } from './engine'
import { MARKUP } from './markup'
import { zhText } from './zhText.testing'

const CONCEPT = 'c-old'

const emptyWeek: WeeklyReview = {
  week: { start: '2026-11-02', end: '2026-11-08' },
  numbers: { changes: 0, changes_by_kind: {}, reviews: 0, plans_confirmed: 0, plan_items: 0, plan_items_done: 0, recall_answers: 0, observations: 0, empty: true },
  evidence: [],
  latest_ended_week: null,
  summary: null,
}

let mapRoot: HTMLElement
let handle: ReplicaHandle | null = null
let mounted: { view: string; shelf: string | null } | null = null
let conceptAsked: string[] = []

const adapter = (domains: ReplicaAdapter['domains']): ReplicaAdapter => ({
  dev: false,
  text: zhText,
  dateline: '11 月 9 日',
  greeting: '早安。',
  todayHTML: '',
  letter: () => ({ props: '', html: '' }),
  domains,
  links: [],
  unknowns: [],
  districts: null,
  setAutomation: async () => undefined,
  history: null,
  concept: (id) => {
    conceptAsked.push(id)
    return id === CONCEPT ? { label: '檢索', description: '概念正文', confirmed: true, sources: [], shelves: [] } : undefined
  },
  newChat: () => undefined,
  openChat: () => undefined,
  send: () => undefined,
  search: () => undefined,
  startTour: () => undefined,
  openPanel: () => undefined,
  onView: () => undefined,
  onTheme: () => undefined,
  weekly: { load: () => Promise.resolve(emptyWeek), write: () => Promise.reject(new Error('no model')) },
  library: {
    mount: (_el, route) => { mounted = { view: route.view, shelf: route.shelf } },
    crumbs: () => [],
    palette: () => [],
    staged: () => 0,
    proposals: () => 0,
    reorgLabel: () => '整理檔案庫', around: () => ({ shelf: null, first: null, refined: null, ready: true }),
  },
  self: { mount: () => undefined },
  you: [],
  together: null,
  timeline: { load: () => Promise.resolve([]), resolve: () => [], text: (key) => key, lang: () => 'zh-TW' },
})

const region = (concepts: { id: string; label: string; n: number }[]): ReplicaAdapter['domains'] =>
  [{ id: 'dom_sai', label: 'Sai', count: 4, concepts: concepts.map((c) => ({ kind: 'concept' as const, ...c })) }]

function start(domains: ReplicaAdapter['domains']) {
  handle?.destroy()
  mapRoot?.remove()
  mapRoot = document.createElement('div')
  document.body.append(mapRoot)
  mapRoot.innerHTML = MARKUP
  handle = startReplica(mapRoot, adapter(domains))
}

const settle = () => new Promise((r) => setTimeout(r, 40))
const level = () => mapRoot.querySelector('#stage')?.className ?? ''
const conceptShown = () => (mapRoot.querySelector('#tdoc')?.textContent ?? '').includes('概念正文')
async function until(ok: () => boolean) {
  for (let i = 0; i < 40 && !ok(); i++) await new Promise((r) => setTimeout(r, 50))
}
async function backToDomain() {
  await handle?.go('district:r_0')
  await until(() => level() === 'lv-district')
  await settle()
  mounted = null
  conceptAsked = []
}
const plus = () => mapRoot.querySelector<HTMLElement>('#zin')?.click()

beforeEach(() => {
  location.hash = ''
  history.replaceState(null, '', '/')
  localStorage.clear()
  mounted = null
  conceptAsked = []
  void setAppLocale('zh-TW')
})

afterEach(() => {
  handle?.destroy()
  handle = null
  mapRoot?.remove()
})

describe('the + control enters the same node a click opens', () => {
  it('opens the concept page by click and by + on the picked node', async () => {
    start(region([{ id: CONCEPT, label: '檢索', n: 1 }, { id: 'c-2', label: '其他', n: 2 }]))
    await backToDomain()
    mapRoot.querySelector<HTMLElement>(`#mapside [data-t="rc_${CONCEPT}"]`)?.click()
    await until(conceptShown)
    expect(conceptAsked).toContain(CONCEPT)

    await backToDomain()
    plus()
    await until(() => level() === 'lv-topic' && conceptShown())
    expect(level()).toBe('lv-topic')
    expect(conceptAsked).toContain(CONCEPT)
    expect(mounted).toBeNull()
  }, 20_000)

  it('does not pick the first node when nothing is picked in a domain with many nodes', async () => {
    start(region([{ id: CONCEPT, label: '檢索', n: 1 }, { id: 'c-2', label: '其他', n: 2 }]))
    await backToDomain()
    expect(mapRoot.querySelectorAll('#map .top.ft')).toHaveLength(0)
    plus()
    await settle()
    await settle()
    expect(level()).toBe('lv-district')
    expect(mounted).toBeNull()
    expect(conceptAsked).toEqual([])
  }, 20_000)

  it('enters the only node of a one-node domain', async () => {
    start(region([{ id: CONCEPT, label: '檢索', n: 1 }]))
    await backToDomain()
    plus()
    await until(() => level() === 'lv-topic' && conceptShown())
    expect(conceptAsked).toContain(CONCEPT)
  }, 20_000)
})
