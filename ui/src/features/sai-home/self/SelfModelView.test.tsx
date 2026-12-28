/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { PersonalContextClaim, Portrait, PortraitState, SelfDocItem, SelfDocument } from '../../../lib/runtimeApi'
import { OpenAnswerProvider } from '../chat/OpenAnswerProvider'
import { ToastProvider } from '../../../components/Toast'
import { periodOf, touchedAt } from './claims'
import { SelfModelView } from './SelfModelView'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const NOW = new Date()
const daysAgo = (n: number) => new Date(NOW.getTime() - n * 86400_000).toISOString()

const item = (id: string, category: string, over: Partial<SelfDocItem> = {}): SelfDocItem => ({
  id, workspace_id: 'w', category, title: id, content: `內容 ${id}`, origin: 'DECLARED',
  created_at: daysAgo(1), updated_at: daysAgo(1), status: 'active', provenance: 'manual',
  supersedes: null, source_run_ids: [], metadata: {}, lifecycle: 'CONFIRMED', legacy_auto_admitted: false,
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

const portraitState = (over: Partial<PortraitState> = {}): PortraitState => ({
  portrait: null, running: false, enabled: true, route: null, egress_hosts: [], reading_page: true, has_material: false,
  last_run: null, last_outcome: null, ...over,
})

function runtime(rows: Row[], fail?: { status: number; error: string }, portrait: PortraitState = portraitState({ has_material: rows.length > 0 }),
  answer: (path: string, body: unknown) => unknown = () => ({ ok: true, portrait: portrait.portrait }), imageOk = false) {
  const doc = (): SelfDocument => ({
    sections: ['PROFILE', 'PREFERENCE', 'VALUE', 'GOAL', 'PROJECT', 'INTEREST', 'CONSTRAINT', 'LANGUAGE'].map((category) => ({
      category, narrative: null,
      confirmed: rows.filter((r) => r.item.category === category && r.claim.status === 'confirmed').map((r) => r.item),
      candidates: rows.filter((r) => r.item.category === category && r.claim.status === 'candidate').map((r) => r.item),
    })),
    changes: [], route: null,
  })
  const posts: { path: string; body: unknown }[] = []
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '')
    const reply = (status: number, body: unknown) => ({ ok: status < 300, status, json: async () => body })
    if (init?.method === 'POST') {
      posts.push({ path, body: JSON.parse(String(init.body)) })
      if (path.startsWith('/v1/self/portrait/')) return reply(path.endsWith('/refresh') ? 202 : 200, answer(path, posts[posts.length - 1].body))
      const confirmed = path.match(/^\/v1\/claims\/([^/]+)\/confirm$/)
      if (!fail && confirmed) rows.filter((r) => r.claim.id === confirmed[1]).forEach((r) => { r.claim.status = 'confirmed' })
      return fail ? reply(fail.status, { ok: false, error: fail.error }) : reply(200, { ok: true, claim: rows[0].claim })
    }
    if (/\/v1\/context\/[^/]+\/image$/.test(path)) {
      if (!imageOk) return reply(404, { ok: false, error: 'image_missing' })
      return { ok: true, status: 200, blob: async () => new Blob([Uint8Array.from([137, 80, 78, 71])], { type: 'image/png' }) }
    }
    if (path.startsWith('/v1/self/document')) return reply(200, { ok: true, document: doc() })
    if (path.startsWith('/v1/self/portrait')) return reply(200, { ok: true, ...portrait })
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

async function draw(onStart?: () => void, onOpenNote?: () => void) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(<MemoryRouter><ToastProvider><OpenAnswerProvider openThread={async () => true}><SelfModelView onStart={onStart} onOpenNote={onOpenNote} /></OpenAnswerProvider></ToastProvider></MemoryRouter>)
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
const openMenu = async (claimId: string) => {
  await act(async () => { document.querySelector<HTMLButtonElement>(`[data-claim-id="${claimId}"] [aria-haspopup="menu"]`)!.click() })
}
const menuItems = async (claimId: string) => {
  await openMenu(claimId)
  const labels = [...document.querySelectorAll('[role="menuitem"]')].map((b) => b.textContent)
  await act(async () => { document.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })) })
  return labels
}
const menuItem = (label: string) => [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((b) => b.textContent === label)

describe('SelfModelView', () => {
  it('shows a real empty state that leads to 你認識的你', async () => {
    const { posts } = runtime([])
    const onStart = vi.fn()
    const onOpenNote = vi.fn()
    await draw(onStart, onOpenNote)
    expect(text()).toContain('Sai 還不認識你')
    expect(document.querySelector('[data-mock]')).toBeNull()
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '到「你認識的你」寫下你自己')!.click() })
    expect(onOpenNote).toHaveBeenCalledOnce()
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '寫下第一條個人脈絡')!.click() })
    expect(onStart).toHaveBeenCalledOnce()
    expect(posts).toEqual([])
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
    expect(buttonIn('ctx_v', '確認')).toBeUndefined()
    expect(['確認', '更正'].every((l) => buttonIn('ctx_g', l))).toBe(true)
    expect(await menuItems('ctx_g')).toEqual(['不對', '收起來', '標為身體的限制'])
    expect(buttonIn('ctx_g', '不對')).toBeTruthy()
  })

  it('shows the mark of a limit on the body and changes it from the menu', async () => {
    const { fetch } = runtime([
      row('ctx_yes', 'CONSTRAINT', 'I have an EpiPen for nuts', { body_limit_shown: true }),
      row('ctx_no', 'CONSTRAINT', '我對加班過敏', { body_limit_shown: false }),
      row('ctx_none', 'CONSTRAINT', '預算三千元', { body_limit_shown: null }),
    ])
    await draw()
    const badges = (id: string) => [...document.querySelectorAll(`[data-claim-id="${id}"] .d-badge`)].map((x) => x.textContent)
    expect([badges('ctx_yes'), badges('ctx_no'), badges('ctx_none')]).toEqual([['你說的', '身體的限制'], ['你說的', '不是身體的限制'], ['你說的']])
    const sent = () => fetch.mock.calls.filter(([, init]) => init?.method === 'PATCH').map(([url, init]) => [new URL(url).pathname, JSON.parse(String(init!.body))])
    await openMenu('ctx_yes')
    await act(async () => { menuItem('不是身體的限制')!.click() })
    await settle()
    await openMenu('ctx_no')
    await act(async () => { menuItem('標為身體的限制')!.click() })
    await settle()
    expect(sent()).toEqual([['/v1/context/ctx_yes', { body_limit: false }], ['/v1/context/ctx_no', { body_limit: true }]])
  })

  it('sends the mark that is on the screen with a confirmation, and nothing when the page shows no mark', async () => {
    const { posts } = runtime([
      row('ctx_yes', 'CONSTRAINT', '我對花生過敏', { body_limit_shown: true }, 'candidate'),
      row('ctx_no', 'CONSTRAINT', '我對加班過敏', { body_limit_shown: false }, 'candidate'),
      row('ctx_none', 'CONSTRAINT', '預算三千元', { body_limit_shown: null }, 'candidate'),
    ])
    await draw()
    for (const id of ['ctx_yes', 'ctx_no', 'ctx_none']) {
      await act(async () => { buttonIn(id, '確認')!.click() })
      await settle()
    }
    expect(posts.map((p) => p.body)).toEqual([{ version: 1, body_limit_shown: true }, { version: 1, body_limit_shown: false }, { version: 1 }])
  })

  it('adds a marked limit from 新增限制, and keeps the text when it is not saved', async () => {
    const limit = `I have an EpiPen for nuts. ${'Hazelnuts are the worst. '.repeat(12)}`.trim()
    const find = (label: string) => [...document.querySelectorAll('button')].find((x) => x.textContent === label) as HTMLButtonElement
    const write = async () => {
      await act(async () => { find('新增限制').click() })
      const field = document.querySelector<HTMLTextAreaElement>('[role="dialog"] textarea')!
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(field, ` ${limit} `)
        field.dispatchEvent(new Event('input', { bubbles: true }))
      })
      await act(async () => { find('存下').click() })
      await settle()
    }
    const { posts } = runtime([row('ctx_v', 'VALUE', '慢慢來')])
    await draw()
    await write()
    expect(posts).toEqual([{ path: '/v1/context', body: { category: 'CONSTRAINT', title: limit.slice(0, 40), content: limit, body_limit: true } }])
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    runtime([row('ctx_v', 'VALUE', '慢慢來')], { status: 500, error: 'disk' })
    await write()
    expect(document.querySelector<HTMLTextAreaElement>('[role="dialog"] textarea')?.value).toContain(limit)
    expect(text()).toContain('沒有存成功')
  })

  it('lists an admitted project under 目標, with 已採用 and 不對', async () => {
    const { posts } = runtime([row('ctx_p', 'PROJECT', '我正在做一個讀書會網站。', { origin: 'DECLARED', lifecycle: 'ADMITTED' })])
    await draw()
    expect(headings('h3')).toEqual(['專案'])
    expect(text()).toContain('已採用')
    await act(async () => { buttonIn('ctx_p', '不對')!.click() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/claims/ctx_p/reject', body: { version: 1 } }])
  })

  it('crosses out with the version the person saw', async () => {
    const { posts } = runtime([row('ctx_v', 'VALUE', '你重視邊界', {}, 'confirmed', 3)])
    await draw()
    await openMenu('ctx_v')
    await act(async () => { menuItem('不對')!.click() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/claims/ctx_v/reject', body: { version: 3 } }])
    expect(text()).toContain('已劃掉')
  })

  it('says so when the sentence changed elsewhere', async () => {
    runtime([row('ctx_v', 'VALUE', '你重視邊界')], { status: 409, error: 'stale_version' })
    await draw()
    await openMenu('ctx_v')
    await act(async () => { menuItem('收起來')!.click() })
    await settle()
    expect(text()).toContain('這一句剛在別處改過')
  })
})

describe('只看待確認', () => {
  const instagram = { metadata: { source: 'collection_intake', signals: ['instagram_export'], collection_path: 'instagram/instagram-2024-05.md' } }
  const pendingOnly = async () => {
    await act(async () => { document.querySelector<HTMLButtonElement>('[data-pending-only]')!.click() })
    await settle()
  }
  const key = async (claimId: string, k: string) => {
    await act(async () => { document.querySelector(`[data-claim-id="${claimId}"]`)!.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })) })
    await settle()
  }

  it('lists every candidate alone, with its import, and confirms the picked ones in one go', async () => {
    const { posts } = runtime([
      row('ctx_v', 'VALUE', '你重視邊界'),
      row('ctx_a', 'PREFERENCE', '你喜歡茶', {}, 'candidate', 2),
      row('ctx_b', 'GOAL', '你想跑半馬', { ...instagram, body_limit_shown: false }, 'candidate'),
    ])
    await draw()
    expect(document.querySelector('[data-pending-only]')!.closest('label')!.textContent).toBe('只看待確認')
    await pendingOnly()
    expect(document.querySelector('[data-claim-id="ctx_v"]')).toBeNull()
    expect([...document.querySelectorAll('[data-review-row]')].map((r) => r.getAttribute('data-claim-id'))).toEqual(['ctx_a', 'ctx_b'])
    expect(text()).toContain('來自 2024-05 的 Instagram 貼文')
    await act(async () => { [...document.querySelectorAll('label')].find((l) => l.textContent === '全選（2）')!.querySelector('input')!.click() })
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '確認勾選的（2）')!.click() })
    await settle()
    expect(posts).toEqual([
      { path: '/v1/claims/ctx_a/confirm', body: { version: 2 } },
      { path: '/v1/claims/ctx_b/confirm', body: { version: 1, body_limit_shown: false } },
    ])
    expect(text()).toContain('已確認 2 條')
  })

  const heldBatch = async () => {
    const { posts } = runtime([
      row('ctx_a', 'PREFERENCE', '你喜歡茶', {}, 'candidate'),
      row('ctx_b', 'PREFERENCE', '你喜歡咖啡', {}, 'candidate'),
    ])
    const answer = globalThis.fetch
    let release = () => {}
    const held = new Promise<void>((r) => { release = r })
    vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') await held
      return answer(url, init)
    })
    await draw()
    await pendingOnly()
    const pickAll = [...document.querySelectorAll('label')].find((l) => l.textContent === '全選（2）')!.querySelector('input')!
    const start = async () => {
      document.querySelector<HTMLButtonElement>('[data-claim-id="ctx_a"] [aria-haspopup="menu"]')!.focus()
      await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent!.startsWith('確認勾選的'))!.click() })
    }
    const finish = async () => { await act(async () => { release() }); await settle() }
    return { posts, pickAll, start, finish }
  }
  const rowBox = (id: string) => document.querySelector<HTMLInputElement>(`[data-claim-id="${id}"] input[type="checkbox"]`)!

  it('locks every row control and the picks while a batch runs, and keeps focus on 全選 while candidates remain', async () => {
    const { posts, pickAll, start, finish } = await heldBatch()
    await act(async () => { rowBox('ctx_a').click() })
    await start()
    for (const id of ['ctx_a', 'ctx_b']) {
      expect(buttonIn(id, '確認')!.disabled).toBe(true)
      expect(buttonIn(id, '更正')!.disabled).toBe(true)
    }
    expect(document.activeElement).toBe(pickAll)
    const locked = () => [rowBox('ctx_a'), rowBox('ctx_b'), pickAll].map((b) => b.getAttribute('aria-disabled'))
    expect(locked()).toEqual(['true', 'true', 'true'])
    const picks = () => [rowBox('ctx_a').checked, rowBox('ctx_b').checked, pickAll.checked]
    await act(async () => { pickAll.click() })
    expect(picks()).toEqual([true, false, false])
    await act(async () => { rowBox('ctx_b').click() })
    expect(picks()).toEqual([true, false, false])
    await finish()
    expect(posts.map((p) => p.path)).toEqual(['/v1/claims/ctx_a/confirm'])
    expect(document.querySelector('[data-claim-id="ctx_b"]')).not.toBeNull()
    expect(document.activeElement).toBe(pickAll)
    expect([rowBox('ctx_b'), pickAll].map((b) => b.getAttribute('aria-disabled'))).toEqual([null, null])
  })

  it('moves focus to the 只看待確認 switch when the batch confirms the last candidate', async () => {
    const { posts, pickAll, start, finish } = await heldBatch()
    await act(async () => { pickAll.click() })
    await start()
    expect(document.activeElement).toBe(pickAll)
    await finish()
    expect(posts.map((p) => p.path)).toEqual(['/v1/claims/ctx_a/confirm', '/v1/claims/ctx_b/confirm'])
    expect(text()).toContain('沒有待審的推測')
    expect(document.activeElement).toBe(document.querySelector('[data-pending-only]'))
  })

  it('answers the review keys on a row and moves with the arrows', async () => {
    const { posts } = runtime([
      row('ctx_a', 'PREFERENCE', '你喜歡茶', {}, 'candidate'),
      row('ctx_b', 'PREFERENCE', '你喜歡咖啡', {}, 'candidate'),
    ])
    await draw()
    await pendingOnly()
    document.querySelector<HTMLElement>('[data-claim-id="ctx_a"]')!.focus()
    await key('ctx_a', 'ArrowDown')
    expect(document.activeElement?.getAttribute('data-claim-id')).toBe('ctx_b')
    await key('ctx_b', 'n')
    expect(posts).toEqual([{ path: '/v1/claims/ctx_b/reject', body: { version: 1 } }])
    await key('ctx_a', 'e')
    expect(document.querySelector('textarea')?.value).toBe('你喜歡茶')
  })

  it('leaves the row alone for keys pressed in its ⋯ menu', async () => {
    const { posts } = runtime([
      row('ctx_a', 'PREFERENCE', '你喜歡茶', {}, 'candidate'),
      row('ctx_b', 'PREFERENCE', '你喜歡咖啡', {}, 'candidate'),
    ])
    await draw()
    await pendingOnly()
    await openMenu('ctx_a')
    await settle()
    const press = async (k: string) => {
      await act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })) })
      await settle()
    }
    expect(document.activeElement?.textContent).toBe('不對')
    await press('ArrowDown')
    expect(document.activeElement?.textContent).toBe('收起來')
    await press('y')
    expect(document.activeElement?.getAttribute('role')).toBe('menuitem')
    expect(posts).toEqual([])
  })

  it('says so when no candidate is left', async () => {
    const rows = [row('ctx_a', 'PREFERENCE', '你喜歡茶', {}, 'candidate')]
    runtime(rows)
    await draw()
    await pendingOnly()
    rows[0].claim.status = 'confirmed'
    await act(async () => { buttonIn('ctx_a', '確認')!.click() })
    await settle()
    expect(text()).toContain('沒有待審的推測')
    expect(document.querySelector('[data-pending-only]')).not.toBeNull()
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

const ROUTE = { provider: 'qwen', model: 'qwen-plus', external: true }
const article = (over: Partial<Portrait['sections'][number]> = {}): Portrait => ({
  version_id: 'por_1', version: 3, title: '你是慢慢想清楚的人', locale: 'zh-TW', updated_at: daysAgo(0),
  sections: [{
    id: 'sec_a', heading: '做決定', author: 'SAI', rev: 2, text: '', proposal: null, items: ['ctx_v'],
    sentences: [
      { id: 's1', text: '你做決定前需要時間。', basis: 'CONFIRMED', cites: [{ kind: 'pc', id: 'ctx_v', title: '沉澱', content: '決策前需要時間沉澱', category: 'VALUE', settled: true, claim_id: 'ctx_v' }] },
      { id: 's2', text: '你可能偏內向。', basis: 'GUESS', cites: [{ kind: 'pc', id: 'ctx_g', title: '內向', content: '可能偏內向', category: 'VALUE', settled: false, claim_id: 'ctx_g' }] },
      { id: 's3', text: '你寫到：你喜歡登山。', basis: 'SELF_PAGE', cites: [{ kind: 'page', version_id: 'ayn_1', quote: '興趣 我喜歡登山' }] },
      { id: 's4', text: '你最近在學陶藝。', basis: 'CONVERSATION', cites: [{ kind: 'msg', id: 'msg_1', thread_id: 'thr_1', thread_title: '週末', at: daysAgo(2), text: '我最近在學陶藝' }] },
    ],
    ...over,
  }],
})

describe('the article Sai writes', () => {
  it.each([
    [true, false, '文字要交給本機的模型：qwen2.5:7b（本機）。'],
    [true, true, '文字先交給本機的模型：qwen2.5:7b（本機）。它沒有回答時會改用其他服務，文字就要送出這台電腦。'],
    [false, true, '文字要送出這台電腦，使用的模型：qwen2.5:7b。'],
  ])('says where the text goes: local %s, can leave %s', async (local, external, line) => {
    runtime([], undefined, portraitState({ portrait: article(), has_material: true,
      route: { provider: 'local_openai_compatible', model: 'qwen2.5:7b', local, external } }))
    await draw()
    expect(text()).toContain(line)
  })

  it('labels guesses and notes, opens a sentence\'s sources, and puts the cited claims under the section', async () => {
    runtime([row('ctx_v', 'VALUE', '你重視沉澱'), row('ctx_o', 'GOAL', '你想跑半馬')], undefined,
      portraitState({ portrait: article(), route: ROUTE, has_material: true }))
    await draw()
    expect(text()).toContain('你是慢慢想清楚的人')
    expect(text()).toContain('Sai 推測')
    expect(text()).toContain('你自己寫的，尚未驗證')
    expect(text()).toContain('Qwen / qwen-plus')
    const say = (t: string) => [...document.querySelectorAll<HTMLButtonElement>('.sn-portrait-say')].find((b) => b.textContent === t)!
    await act(async () => { say('你最近在學陶藝。').click() })
    expect(text()).toContain('「我最近在學陶藝」')
    await act(async () => { say('你寫到：你喜歡登山。').click() })
    expect(text()).toContain('「興趣 我喜歡登山」')
    const basis = document.querySelector('#portrait-section-sec_a .sn-portrait-basis')!
    expect(basis.querySelector('[data-claim-id="ctx_v"]')).toBeTruthy()
    expect(document.querySelectorAll('[data-claim-id="ctx_v"]')).toHaveLength(1)
    expect(text()).toContain('其他依據')
    expect(document.querySelector('.sn-self-layer [data-claim-id="ctx_o"]')).toBeTruthy()
  })

  it('saves an edited section with its rev and marks it as the person\'s', async () => {
    const mine = article({ author: 'USER', text: '我自己寫的。', sentences: [], rev: 3, items: [] })
    const { posts } = runtime([], undefined, portraitState({ portrait: article(), route: ROUTE, has_material: true }),
      () => ({ ok: true, portrait: mine }))
    await draw()
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '編輯')!.click() })
    const area = document.querySelector<HTMLTextAreaElement>('#portrait-section-sec_a textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, '我自己寫的。')
      area.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { document.querySelector<HTMLFormElement>('#portrait-section-sec_a form')!.requestSubmit() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/self/portrait/sections/sec_a', body: { heading: '做決定', text: '我自己寫的。', base_rev: 2 } }])
    expect(text()).toContain('你寫的')
    expect(text()).toContain('我自己寫的。')
  })

  it('offers Sai\'s new text for a section the person wrote, to accept or dismiss', async () => {
    const mine = article({ author: 'USER', text: '我自己寫的。', sentences: [], items: [], proposal: { heading: '做決定', text: 'Sai 的新寫法。' } })
    const { posts } = runtime([], undefined, portraitState({ portrait: mine, route: ROUTE, has_material: true }))
    await draw()
    expect(text()).toContain('Sai 想更新這段')
    expect(text()).toContain('Sai 的新寫法。')
    await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '忽略')!.click() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/self/portrait/sections/sec_a/proposal', body: { action: 'dismiss', base_rev: 2 } }])
  })

  it('asks Sai to write once when the tab opens with no article', async () => {
    const { posts } = runtime([row('ctx_v', 'VALUE', '你重視沉澱')], undefined, portraitState({ route: ROUTE, has_material: true }),
      () => ({ ok: true, started: false, reason: 'exists' }))
    await draw()
    expect(posts.filter((p) => p.path === '/v1/self/portrait/refresh')).toEqual([
      { path: '/v1/self/portrait/refresh', body: { trigger: 'open', locale: 'zh-TW' } }])
  })

  it('a press sends the hosts of its line; when they changed nothing is written and the line is read again', async () => {
    const custom = (local: boolean) => ({ provider: 'local_openai_compatible', model: 'qwen2.5:7b', local, external: !local })
    const shown = portraitState({ portrait: article(), route: custom(true), egress_hosts: ['127.0.0.1'], has_material: true })
    const { posts, fetch } = runtime([], undefined, shown)
    const served = fetch.getMockImplementation()!
    fetch.mockImplementation(async (url, init) => {
      const answer = await served(url, init)
      if (!url.endsWith('/refresh')) return answer
      Object.assign(shown, { route: custom(false), egress_hosts: ['192.168.1.20'] })
      return { ok: false, status: 409, json: async () => ({ ok: false, error: 'consent_mismatch', reason: 'egress_host_changed' }) }
    })
    await draw()
    const press = async () => { await act(async () => { [...document.querySelectorAll('button')].find((b) => b.textContent === '立即更新')!.click() }); await settle() }
    await press()
    expect(text()).toContain('模型服務變了，所以沒有送出。')
    expect(text()).toContain('文字要送出這台電腦，使用的模型：qwen2.5:7b。')
    await press()
    expect(posts.map((p) => p.body)).toEqual([['127.0.0.1'], ['192.168.1.20']].map((egress_hosts) => ({ trigger: 'button', locale: 'zh-TW', egress_hosts })))
  })

  it('says it is turned off, and asks for nothing', async () => {
    const { posts } = runtime([row('ctx_v', 'VALUE', '你重視沉澱')], undefined, portraitState({ enabled: false, route: ROUTE, has_material: true }))
    await draw()
    expect(text()).toContain('已在設定關閉')
    expect(posts).toEqual([])
  })
})

describe('a text preference imported from a folder', () => {
  it('names the folder in the 依據 above and on its card, under one Sai 推測 label', async () => {
    runtime([
      row('ctx_v', 'PREFERENCE', '先講結論', {
        origin: 'INFERRED', lifecycle: 'CANDIDATE',
        metadata: { source: 'collection_intake', collection_id: 'col_ab', collection_path: '喜歡的貼文風格/開頭.md' },
        source: { provenance: 'imported', origin: 'INFERRED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
      }, 'candidate'),
      row('ctx_o', 'PREFERENCE', '短句', {
        origin: 'INFERRED', lifecycle: 'CANDIDATE',
        metadata: { source: 'collection_intake', collection_id: 'col_ab', collection_path: '喜歡的貼文風格/短句.md' },
        source: { provenance: 'imported', origin: 'INFERRED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
      }, 'candidate'),
      row('ctx_f', 'PREFERENCE', '少用驚嘆號', {
        origin: 'INFERRED', lifecycle: 'CANDIDATE',
        metadata: { source: 'collection_intake', collection_id: 'col_cd', collection_path: '語氣.md' },
        source: { provenance: 'imported', origin: 'INFERRED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
      }, 'candidate'),
    ], undefined, portraitState({ portrait: article(), route: ROUTE, has_material: true }))
    await draw()
    const basis = document.querySelector('#portrait-section-sec_a .sn-portrait-basis [data-claim-id="ctx_v"]')!
    expect(basis.textContent).toContain('匯入自「喜歡的貼文風格」資料夾')
    expect(document.querySelector('.sn-self-layer [data-claim-id="ctx_o"]')?.textContent).toContain('匯入自「喜歡的貼文風格」資料夾')
    expect(text()).not.toContain('沒有記錄來自哪段對話')
    expect(text()).not.toContain('來源推得')
    expect(basis.textContent).toContain('Sai 推測')
    const single = document.querySelector('[data-claim-id="ctx_f"]')?.textContent
    expect(single).toContain('匯入的檔案')
    expect(single).not.toContain('資料夾')
  })
})

describe('an admitted statement', () => {
  it('shows 已採用 and 不對, and 不對 rejects it', async () => {
    const { posts } = runtime([
      row('ctx_a', 'PREFERENCE', '我比較喜歡用表格整理資料。', {
        origin: 'DECLARED', lifecycle: 'ADMITTED',
      }, 'confirmed'),
    ])
    await draw()
    expect(text()).toContain('已採用')
    expect(text()).not.toContain('你已確認')
    expect(buttonIn('ctx_a', '確認')).toBeUndefined()
    expect(buttonIn('ctx_a', '不對')).toBeTruthy()
    await act(async () => { buttonIn('ctx_a', '不對')!.click() })
    await settle()
    expect(posts).toEqual([{ path: '/v1/claims/ctx_a/reject', body: { version: 1 } }])
  })
})

describe('imported style image', () => {
  const path = '喜歡的貼文風格/s1.jpg'
  const stored = `風格參考圖（style reference image）：${path}`
  const styleRow = (imageOk: boolean) => runtime([
    row('ctx_s', 'PREFERENCE', stored, {
      content: stored, title: 's1.jpg', origin: 'INFERRED',
      metadata: { source: 'collection_intake', collection_id: 'col_ab', collection_path: path },
      source: { provenance: 'imported', origin: 'INFERRED', thread_title: null, run_count: 0, quote: null, daily_review: false, turn: null },
    }, 'candidate'),
  ], undefined, undefined, undefined, imageOk)

  it('shows the folder title, the import line and a picture that opens large', async () => {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:style')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    styleRow(true)
    await draw()
    expect(text()).toContain('風格參考圖 · 喜歡的貼文風格')
    expect(text()).toContain('匯入自「喜歡的貼文風格」資料夾')
    expect(text()).not.toContain('沒有記錄來自哪段對話')
    expect(text()).not.toContain('s1.jpg')
    expect(text()).not.toContain('style reference image')
    const thumb = document.querySelector<HTMLButtonElement>('[data-claim-id="ctx_s"] .sn-self-thumb')
    expect(thumb?.querySelector('img')).not.toBeNull()
    await act(async () => { thumb!.click() })
    await settle()
    const dialog = document.querySelector('[role="dialog"]')
    expect(dialog?.querySelector('img')?.getAttribute('alt')).toBe('風格參考圖 · 喜歡的貼文風格')
  })

  it('says the picture is missing instead of showing a broken image', async () => {
    styleRow(false)
    await draw()
    expect(text()).toContain('這張圖找不到')
    expect(text()).toContain('匯入自「喜歡的貼文風格」資料夾')
    expect(document.querySelector('[data-claim-id="ctx_s"] img')).toBeNull()
  })
})
