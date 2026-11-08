/**
 * @vitest-environment happy-dom
 *
 * Sai's view of you reads Personal Context through the claim contract: layers, categories, time; one word per
 * action, each sent with the version the person saw; a real empty state; never the confidence number.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { PersonalContextClaim, SelfDocItem, SelfDocument } from '../../../lib/runtimeApi'
import { HighlightProvider } from '../highlight/HighlightStore'
import { ToastProvider } from '../shell/Toast'
import { periodOf, touchedAt } from './claims'
import { SelfModelView } from './SelfModelView'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const NOW = new Date()
const daysAgo = (n: number) => new Date(NOW.getTime() - n * 86400_000).toISOString()

const item = (id: string, category: string, over: Partial<SelfDocItem> = {}): SelfDocItem => ({
  id, workspace_id: 'w', category, title: id, content: `內容 ${id}`, origin: 'DECLARED',
  created_at: daysAgo(1), updated_at: daysAgo(1), status: 'active', provenance: 'manual',
  confidence: 0.87, supersedes: null, source_run_ids: [], metadata: {}, lifecycle: 'CONFIRMED', legacy_auto_admitted: false,
  needs_reconfirmation: false,
  source: { provenance: 'manual', origin: 'DECLARED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
  claim: { id, version: 1 },
  ...over,
} as SelfDocItem)

type Row = { item: SelfDocItem; claim: PersonalContextClaim }
const row = (id: string, category: string, text: string, over: Partial<SelfDocItem> = {}, status: PersonalContextClaim['status'] = 'confirmed', version = 1): Row => ({
  item: item(id, category, { ...over, claim: { id, version } }),
  claim: { id, version, text, status, at: daysAgo(1) },
})

function runtime(rows: Row[], fail?: { status: number; error: string }) {
  const doc: SelfDocument = {
    sections: ['PROFILE', 'PREFERENCE', 'VALUE', 'GOAL', 'INTEREST', 'CONSTRAINT', 'LANGUAGE'].map((category) => ({
      category, narrative: null,
      confirmed: rows.filter((r) => r.item.category === category && r.claim.status === 'confirmed').map((r) => r.item),
      candidates: rows.filter((r) => r.item.category === category && r.claim.status === 'candidate').map((r) => r.item),
    })),
    changes: [], route: null,
  }
  const posts: { path: string; body: unknown }[] = []
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '')
    const reply = (status: number, body: unknown) => ({ ok: status < 300, status, json: async () => body })
    if (init?.method === 'POST') {
      posts.push({ path, body: JSON.parse(String(init.body)) })
      return fail ? reply(fail.status, { ok: false, error: fail.error }) : reply(200, { ok: true, claim: rows[0].claim })
    }
    if (path.startsWith('/v1/self/document')) return reply(200, { ok: true, document: doc })
    const scope = new URL(`http://x${path}`).searchParams.get('scope') ?? ''
    const category = scope.split(':')[1]
    return reply(200, { ok: true, claims: rows.filter((r) => r.item.category === category).map((r) => r.claim), count: 0, integrity: {} })
  })
  vi.stubGlobal('fetch', fetch)
  return { fetch, posts }
}

let root: Root | null = null
let host: HTMLElement | null = null
const settle = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)) })

async function draw(onStart?: () => void) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(<MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}><SelfModelView onStart={onStart} /></HighlightProvider></ToastProvider></MemoryRouter>)
  })
  await settle()
}
afterEach(async () => {
  vi.unstubAllGlobals()
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
})

const text = () => document.body.textContent ?? ''
const headings = (tag: string) => [...document.querySelectorAll(tag)].map((h) => h.textContent)
const buttonIn = (claimId: string, label: string) =>
  [...document.querySelectorAll(`[data-claim-id="${claimId}"] button`)].find((b) => b.textContent === label) as HTMLButtonElement | undefined

describe('SelfModelView', () => {
  it('shows a real empty state with one next step', async () => {
    runtime([])
    const onStart = vi.fn()
    await draw(onStart)
    expect(text()).toContain('Sai 還不認識你')
    expect(document.querySelector('[data-mock]')).toBeNull()
    const start = [...document.querySelectorAll('button')].find((b) => b.textContent === '寫下第一條個人脈絡')!
    await act(async () => { start.click() })
    expect(onStart).toHaveBeenCalledOnce()
  })

  it('puts each statement in its layer, category and time, and never shows the confidence number', async () => {
    runtime([
      row('ctx_v', 'VALUE', '你寧可慢，也不要資料外流'),
      row('ctx_g', 'GOAL', '你想在年底前跑完半馬', { created_at: daysAgo(400) }, 'candidate'),
    ])
    await draw()
    expect(headings('h2')).toEqual(['自我', '目標'])
    expect(headings('h3')).toEqual(['重視', '目標'])
    expect(headings('h4')).toEqual(['這陣子的你', '以前的你'])
    expect(text()).toContain('你寧可慢，也不要資料外流')
    expect(text()).not.toContain('0.87')
    expect(text()).not.toContain('87%')
    // One word per action; 確認 only for what Sai guessed.
    expect(buttonIn('ctx_v', '確認')).toBeUndefined()
    expect(['確認', '更正', '劃掉', '收起來'].every((l) => buttonIn('ctx_g', l))).toBe(true)
  })

  it('crosses out with the version the person saw', async () => {
    const { posts } = runtime([row('ctx_v', 'VALUE', '你重視邊界', {}, 'confirmed', 3)])
    await draw()
    await act(async () => { buttonIn('ctx_v', '劃掉')!.click() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/claims/ctx_v/reject', body: { version: 3 } }])
    expect(text()).toContain('已劃掉')
  })

  it('says so when the sentence changed elsewhere', async () => {
    runtime([row('ctx_v', 'VALUE', '你重視邊界')], { status: 409, error: 'stale_version' })
    await draw()
    await act(async () => { buttonIn('ctx_v', '收起來')!.click() })
    await settle()
    expect(text()).toContain('這一句剛在別處改過')
  })
})

describe('time layers', () => {
  it('uses the later of creation and confirmation', () => {
    const claim = { id: 'c', version: 1, text: '', status: 'confirmed' as const, at: '2020-01-01T00:00:00Z' }
    expect(touchedAt(claim, null)).toBe('2020-01-01T00:00:00Z')
    expect(touchedAt(claim, item('c', 'VALUE', { created_at: '2024-01-01T00:00:00Z', metadata: { confirmed_at: '2026-02-01T00:00:00Z' } }))).toBe('2026-02-01T00:00:00Z')
    expect(touchedAt(claim, item('c', 'VALUE', { created_at: '2024-01-01T00:00:00Z' }))).toBe('2024-01-01T00:00:00Z')
  })

  it('splits 30 days, this year, before', () => {
    const now = new Date(2026, 10, 8, 12)
    expect(periodOf(new Date(2026, 9, 20).toISOString(), now)).toBe('recent')
    expect(periodOf(new Date(2026, 1, 1).toISOString(), now)).toBe('year')
    expect(periodOf(new Date(2025, 11, 31).toISOString(), now)).toBe('earlier')
    expect(periodOf('not a date', now)).toBe('earlier')
  })
})
