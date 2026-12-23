/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { ClaimCheckJob, ClaimCheckRecord, ClaimEvidenceView, SupportCheckPreview, TopicClaim } from '../../../lib/runtimeApi'
import { LibraryClaims, SummaryVersions, TopicClaims } from './TopicReview'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: Record<string, unknown> | null }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

const ev = (over: Partial<ClaimEvidenceView>): ClaimEvidenceView => ({
  id: 'e1', side: 'support', ref: { source_id: 'a', segment_id: null, quote: '成本降低 30%', independence_key: 'a', source_rev: 'abcdef123456', origin: 'essence' },
  quote_check: { label: 'SUPPORTED' }, support_label: 'UNCHECKED', model: null, current: true, counted: 'quote_only', at: '2026-11-08T00:00:00Z', ...over,
})
const claim = (over: Partial<TopicClaim>): TopicClaim => ({
  id: 'clm_1', version: 1, text: '成本降低 30%', status: 'candidate', review: 'none', conditions: [], support: [ev({})], counter: [],
  support_count: 0, quote_only_count: 1, mismatch_count: 0, counter_count: 0, at: '2026-11-08T00:00:00Z', ...over,
})
const preview = (over: Partial<SupportCheckPreview> = {}): SupportCheckPreview => ({
  ok: true, error: null, purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], evidence: 1, calls: 1,
  tokens_est: 2100, price: null, scope: 'sc1', ...over,
})

const record = (over: Partial<ClaimCheckRecord> = {}): ClaimCheckRecord => ({
  v: 1, kind: 'support', region_id: 'dom_1', at: '2026-11-14T07:05:00Z', provider: 'mock', model: 'mock-v0', calls: 1, planned_calls: 1,
  asked: 1, labelled: 1, error: null, results: [{ claim_id: 'clm_1', text: '成本降低 30%', quote: '成本降低 30%', model_label: 'ENTAILED', outcome: 'supports' }], ...over,
})
const job = (over: Partial<ClaimCheckJob> = {}): ClaimCheckJob => ({
  id: 'j1', state: 'running', done: 0, total: 1, started_at: '2026-11-14T07:05:00Z', elapsed_s: 0, check: null, error: null, ...over,
})

interface StubOpts {
  claims?: TopicClaim[]
  act?: (url: string) => ReturnType<typeof json>
  preview?: SupportCheckPreview
  versions?: unknown[]
  last?: Partial<Record<'support' | 'contradiction', ClaimCheckRecord>>
  running?: ClaimCheckJob
  status?: ClaimCheckJob
  statusCode?: number
}

function stub(calls: Call[], opts: StubOpts = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/versions/')) return json({ versions: opts.versions ?? [] })
    const check = /\/v1\/claims\/(support|contradiction)-check/.exec(url)
    if (check && url.includes('/jobs/') && opts.statusCode) return json({ ok: false, error: 'not_found' }, opts.statusCode)
    if (check && url.includes('/jobs/')) return json({ ok: true, job: opts.status ?? job({ state: 'done', done: 1, check: record({ kind: check[1] === 'support' ? 'support' : 'contradictions' }) }) })
    if (check && url.includes('/jobs')) return json({ ok: true, job: job() }, 202)
    if (check && method === 'GET') {
      const kind = check[1] as 'support' | 'contradiction'
      const ran = calls.some((c) => c.url.includes(`${kind}-check/jobs/`))
      const last = opts.last?.[kind] ?? (ran ? record({ kind: kind === 'support' ? 'support' : 'contradictions' }) : null)
      return json({ ok: true, preview: opts.preview ?? preview(), last, job: kind === 'support' && !ran ? opts.running ?? null : null })
    }
    if (url.includes('/v1/claims?')) return json({ claims: opts.claims ?? [], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 } })
    if (url.includes('/v1/claims/') && opts.act) return opts.act(url)
    return json({ ok: false, error: 'not_found' }, 404)
  }))
}

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  history.replaceState(null, '')
})

async function draw(node: React.ReactNode) {
  host = document.createElement('div')
  host.className = 'v84r'
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(node) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return host
}
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const click = async (el: Element | null | undefined) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
}
const title = (id: string) => ({ a: 'SPEC.yaml', b: '去年的報告.md' }[id] ?? id)
const openMenu = async (card: Element | null | undefined) => {
  await click(card?.querySelector('[data-testid="v85-claim-menu"]'))
  return [...document.querySelectorAll('[role="menuitem"]')].map((b) => b.textContent)
}
const poll = () => act(async () => { await new Promise((r) => setTimeout(r, 1100)) })

describe('summary versions', () => {
  it('shows one version without a diff, and the diff and reason of the chosen version when there are more', async () => {
    stub([], { versions: [{ id: 'v1', n: 1, text: '甲乙', why: 'first', source_ids: [], at: '2026-11-01T00:00:00Z' }] })
    let el = await draw(<SummaryVersions regionId="dom_edge" language="zh-TW" />)
    expect(el.querySelector('[data-testid="v85-version-diff"]')).toBeNull()
    expect(el.textContent).toContain('第一次萃取')
    act(() => root?.unmount())
    stub([], { versions: [
      { id: 'v1', n: 1, text: '甲乙', why: 'first', source_ids: [], at: '2026-11-01T00:00:00Z' },
      { id: 'v2', n: 2, text: '甲丙', why: 'source_changed', source_ids: [], at: '2026-11-02T00:00:00Z' },
    ] })
    el = await draw(<SummaryVersions regionId="dom_edge" language="zh-TW" />)
    const shown = el.querySelector('[data-testid="v85-version-diff"]')
    expect(shown?.querySelector('del')?.textContent).toBe('乙')
    expect(shown?.querySelector('ins')?.textContent).toBe('丙')
    expect(el.textContent).toContain('第 1 → 2 版')
    await click(el.querySelectorAll('[data-testid="v85-version"]')[0])
    expect(el.querySelector('[data-testid="v85-version-diff"]')).toBeNull()
  })

  it('asks for the region key and the screen language', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw(<SummaryVersions regionId="dom_ai" language="zh-TW" />)
    expect(calls[0].url).toContain(`/v1/versions/${encodeURIComponent('region:dom_ai')}?language=zh-TW`)
    expect(el.querySelector('[data-testid="v85-versions"]'), 'no versions leaves no block').toBeNull()
  })
})

describe('claims', () => {
  it('no region is a real empty state and reads nothing', async () => {
    const calls: Call[] = []
    stub(calls)
    const el = await draw(<TopicClaims regionId={null} title={title} />)
    expect(calls).toHaveLength(0)
    expect(el.textContent).toContain('這個區域還沒有主張')
  })

  it('opening the page reads claims and what each check would ask, and sends nothing to a model', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})] })
    await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(calls.map((c) => `${c.method} ${c.url.replace(/^.*\/v1/, '/v1')}`).sort()).toEqual([
      'GET /v1/claims/contradiction-check?region_id=dom_1', 'GET /v1/claims/support-check?region_id=dom_1', 'GET /v1/claims?region_id=dom_1'])
  })

  it('shows the four counts apart and never calls quote-only evidence support', async () => {
    stub([], { claims: [claim({ support_count: 1, quote_only_count: 2, mismatch_count: 3, counter_count: 4, conditions: ['如果流程標準化'] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const text = (k: string) => el.querySelector(`[data-testid="v85-claim-${k}"]`)?.textContent
    expect([text('support'), text('quote_only'), text('mismatch'), text('counter')]).toEqual(
      ['支持 1', '引文對得上、還沒檢查意思 2', '引文和主張不完全一致 3', '反例 4'])
    expect(el.textContent).toContain('成立條件：如果流程標準化')
    await click([...el.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    const quote = el.querySelector('[data-testid="v85-claim-evidence"]')
    expect(quote?.textContent).toContain('SPEC.yaml · 來源版本 abcdef12')
    expect(quote?.textContent).toContain('引文對得上、還沒檢查意思')
    expect(quote?.textContent).not.toContain('支持')
  })

  it('shows the source version hash only in developer mode', async () => {
    vi.stubEnv('MODE', 'prd')
    vi.resetModules()
    await import('../../../i18n')
    const prd = await import('./TopicReview')
    stub([], { claims: [claim({ support_count: 1 })] })
    const el = await draw(<prd.TopicClaims regionId="dom_1" title={title} />)
    await click([...el.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    const quote = el.querySelector('[data-testid="v85-claim-evidence"]')
    expect(quote?.textContent).toContain('SPEC.yaml')
    expect(quote?.textContent).not.toContain('abcdef12')
  })

  it("lists a claim's own quote counted as 反例 on the counter side with its reason, so the sides match the counts", async () => {
    const own = ev({ id: 'e9', side: 'support', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'negation',
      ref: { source_id: 'c', segment_id: null, quote: '成本沒有降低', independence_key: 'c', source_rev: null, origin: 'essence' } })
    stub([], { claims: [claim({ support: [ev({}), own], counter_count: 1, quote_only_count: 1 }),
      claim({ id: 'clm_2', text: '另一條', support: [ev({ id: 'e5' })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [card, plain] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    expect(card.querySelector('[data-testid="v85-claim-counter"]')?.textContent).toBe('反例 1')
    const see = [...card.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據'))
    expect(see?.textContent).toBe('看證據（2）')
    await click(see)
    const [supportSide, counterSide] = card.querySelector('.lwhy')!.textContent!.split('反例這一側')
    expect(supportSide).toContain('「成本降低 30%」')
    expect(supportSide).not.toContain('成本沒有降低')
    expect(counterSide).toContain('「成本沒有降低」')
    expect(counterSide).not.toContain('沒有。')
    const counterQuotes = [...card.querySelectorAll('[data-testid="v85-claim-evidence"][data-counted="counter"]')]
    expect(counterQuotes).toHaveLength(1)
    expect(card.querySelector('[data-testid="v85-claim-counter-by"]')?.textContent).toBe('本機比對：否定')
    await click([...plain.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    expect(plain.querySelector('.lwhy')!.textContent!.split('反例這一側')[1]).toContain('沒有。')
  })

  it('groups counted counters from one source into one row, so the rows on the counter side equal 反例 n', async () => {
    const ref = (quote: string) => ({ source_id: 'c', segment_id: null, quote, independence_key: 'c', source_rev: null, origin: 'contradiction' })
    const one = ev({ id: 'e7', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'negation', ref: ref('成本沒有降低') })
    const two = ev({ id: 'e8', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'model', ref: ref('成本反而上升') })
    stub([], { claims: [claim({ counter: [one, two], counter_count: 1 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')!
    expect(card.querySelector('[data-testid="v85-claim-counter"]')?.textContent).toBe('反例 1')
    await click([...card.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    const rows = card.querySelectorAll('[data-testid="v85-claim-counter-source"]')
    expect(rows).toHaveLength(1)
    expect(rows[0].textContent).toContain('「成本沒有降低」')
    expect(rows[0].textContent).toContain('「成本反而上升」')
  })

  it('shows 待複核 with the reason beside evidence and still shows the counts', async () => {
    const reasons = [
      ['not_latest', '不是修訂鏈上的最新版'],
      ['hash_mismatch', '來源雜湊和目前內容不同'],
      ['source_missing', '來源不在了'],
    ] as const
    stub([], {
      claims: [claim({
        support_count: 1, quote_only_count: 2, mismatch_count: 3, counter_count: 0,
        support: reasons.map(([reason], i) => ev({
          id: `e${i}`,
          source_check: { state: 'needs_review', reason },
        })),
      })],
    })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    expect(card?.querySelector('[data-testid="v85-claim-support"]')?.textContent).toBe('支持 1')
    expect(card?.querySelector('[data-testid="v85-claim-quote_only"]')?.textContent).toBe('引文對得上、還沒檢查意思 2')
    await click([...card!.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    const marks = [...card!.querySelectorAll('[data-testid="v85-claim-freshness"]')].map((n) => n.textContent)
    expect(marks).toEqual(reasons.map(([, label]) => `待複核 · ${label}`))
  })

  it('shows 未知 for an empty source revision and does not call it 待複核', async () => {
    stub([], { claims: [claim({ support: [ev({ source_check: { state: 'unknown', reason: null }, ref: { source_id: 'a', segment_id: null, quote: '成本降低 30%', independence_key: 'a', source_rev: null, origin: 'essence' } })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click([...el.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    const mark = el.querySelector('[data-testid="v85-claim-freshness"]')
    expect(mark?.textContent).toBe('未知')
    expect(el.textContent).not.toContain('待複核')
  })

  it('offers the r3 actions per status, marks a disputed claim and sends the version the Owner saw', async () => {
    const calls: Call[] = []
    stub(calls, {
      claims: [claim({ status: 'confirmed', review: 'disputed', version: 3, counter_count: 1 })],
      act: () => json({ claim: claim({ status: 'confirmed', review: 'none', version: 4 }) }),
    })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    expect(card?.getAttribute('data-review')).toBe('disputed')
    expect(card?.classList.contains('red')).toBe(true)
    expect(card?.querySelector('.d-btn-primary')).toBeNull()
    expect(card?.querySelector('[data-testid="v85-claim-counter-hint"]')?.textContent).toContain('這條主張有反例')
    expect(await openMenu(card)).toEqual(['仍然成立', '更正', '拒絕', '停用', '收起'])
    await click(document.querySelector('[role="menuitem"][data-action="confirm"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/confirm')
    expect(sent?.body).toEqual({ version: 3 })
    expect(el.querySelector('[data-testid="v85-claim"]')?.getAttribute('data-review')).toBe('none')
  })

  it('a candidate shows one primary 確認 and puts the other actions in a menu that sends the same request', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({ version: 2 })], act: () => json({ claim: claim({ status: 'rejected', version: 3 }) }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    expect([...card!.querySelectorAll('.opts > [data-action]')].map((b) => b.textContent)).toEqual(['看證據（1）', '確認'])
    expect(card?.querySelector('[data-action="confirm"]')?.classList.contains('d-btn-primary')).toBe(true)
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(await openMenu(card)).toEqual(['改寫（仍是候選）', '更正', '拒絕', '收起'])
    await click(document.querySelector('[role="menuitem"][data-action="reject"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/reject')
    expect(sent?.body).toEqual({ version: 2 })
    expect(el.querySelector('[data-testid="v85-claim"]')?.getAttribute('data-status')).toBe('rejected')
  })

  it('a claim whose citation does not match offers evidence first and keeps confirm in the menu', async () => {
    stub([], { claims: [claim({ mismatch_count: 2, quote_only_count: 0 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    const primary = card?.querySelector<HTMLButtonElement>('[data-action="evidence"]')
    expect(primary?.classList.contains('d-btn-primary')).toBe(true)
    expect(primary?.textContent).toContain('看證據')
    expect(card?.querySelector('[data-action="confirm"]')).toBeNull()
    expect(await openMenu(card)).toContain('確認')
    await click(primary)
    expect(card?.querySelector('[data-testid="v85-claim-evidence"]')).toBeTruthy()
  })

  it('shows one row for a repeated claim and opens the other wording', async () => {
    stub([], { claims: [
      claim({ id: 'clm_1', text: '甲' }),
      claim({ id: 'clm_2', text: '甲二', fold_into: 'clm_1', at: '2026-11-09T00:00:00Z' }),
    ] })
    const el = await draw(<LibraryClaims title={title} />)
    expect(el.querySelectorAll('[data-testid="v85-claim"]')).toHaveLength(1)
    expect(el.textContent).not.toContain('甲二')
    await click(el.querySelector('[data-testid="v85-claim-versions"]'))
    expect(el.querySelectorAll('[data-testid="v85-claim"]')).toHaveLength(2)
    expect(el.textContent).toContain('甲二')
  })

  it('the Library list shows the first claims and opens the rest on 看全部, which counts every claim', async () => {
    stub([], { claims: [...['甲', '乙', '丙', '丁', '戊'].map((text, i) => claim({ id: `clm_${i}`, text })), claim({ id: 'clm_9', text: '戊二', fold_into: 'clm_4' })] })
    const el = await draw(<LibraryClaims title={title} limit={3} />)
    const texts = () => [...el.querySelectorAll('[data-testid="v85-claim"] > p')].map((p) => p.textContent)
    expect(texts()).toEqual(['甲', '乙', '丙'])
    const more = el.querySelector('[data-testid="v85-library-claims-more"]')
    expect(more?.textContent).toBe('看全部 6 條')
    await click(more)
    expect(texts()).toEqual(['甲', '乙', '丙', '丁', '戊'])
    expect(more?.textContent).toBe('收起')
  })

  it('a confirmed claim has no primary action, and a counter it already had shows 這條主張有反例', async () => {
    stub([], { claims: [claim({ status: 'confirmed', review: 'none', counter_count: 1 }), claim({ id: 'clm_2', status: 'confirmed' })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [had, clean] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    expect([...had.querySelectorAll('.opts > [data-action]')].map((b) => b.getAttribute('data-action'))).toEqual(['evidence'])
    expect(had.querySelector('[data-testid="v85-claim-counter-hint"]')?.textContent).toContain('這條主張有反例')
    expect(had.textContent).not.toContain('確認之後出現了新的反例')
    expect(clean.querySelector('[data-testid="v85-claim-counter-hint"]')).toBeNull()
    expect(await openMenu(had)).toEqual(['更正', '拒絕', '停用', '收起'])
    expect(el.querySelector('[data-testid="v85-contradiction"]')).toBeNull()
  })

  it('the count row shows only counts above 0 and is gone when all four are 0', async () => {
    stub([], { claims: [claim({ quote_only_count: 2, counter_count: 1 }), claim({ id: 'clm_2', quote_only_count: 0 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [some, none] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    expect(some.querySelector('[data-testid="v85-claim-counts"]')?.textContent).toBe('引文對得上、還沒檢查意思 2反例 1')
    expect(some.querySelector('[data-testid="v85-claim-support"]')).toBeNull()
    expect(some.querySelector('[data-testid="v85-claim-mismatch"]')).toBeNull()
    expect(none.querySelector('[data-testid="v85-claim-counts"]')).toBeNull()
    expect(none.textContent).not.toMatch(/ 0/)
  })

  it('the menu works by keyboard: arrows move, Escape closes and returns focus', async () => {
    stub([], { claims: [claim({})] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const trigger = el.querySelector<HTMLButtonElement>('[data-testid="v85-claim-menu"]')!
    expect(trigger.getAttribute('aria-haspopup')).toBe('menu')
    const key = (target: Element, k: string) => act(async () => { target.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })) })
    trigger.focus()
    await key(trigger, 'ArrowDown')
    expect(trigger.getAttribute('aria-expanded')).toBe('true')
    const items = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
    expect(document.activeElement).toBe(items[0])
    await key(items[0], 'ArrowDown')
    expect(document.activeElement).toBe(items[1])
    await key(items[1], 'ArrowUp')
    await key(items[0], 'ArrowUp')
    expect(document.activeElement).toBe(items[items.length - 1])
    await key(items[items.length - 1], 'Escape')
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('the archive page says candidates need no action', async () => {
    stub([], { claims: [] })
    const el = await draw(<LibraryClaims title={title} />)
    expect(el.querySelector('[data-testid="v85-library-claims"]')?.textContent).toContain('候選主張不需要處理。')
  })

  it('a rejected claim with an old disputed flag shows no red mark and no new-counter line', async () => {
    stub([], { claims: [claim({ status: 'rejected', review: 'disputed' })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    expect(card?.classList.contains('red')).toBe(false)
    expect(el.textContent).not.toContain('確認之後出現了新的反例')
  })

  it('keeps only the latest read: a slow earlier answer does not overwrite it', async () => {
    const empty = { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 }
    let releaseFirst: (v: unknown) => void = () => {}
    let n = 0
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/versions/')) return json({ versions: [] })
      if (url.includes('/v1/claims?')) {
        n += 1
        if (n === 1) return new Promise((r) => { releaseFirst = r })
        return json({ claims: [claim({ id: 'clm_new', text: '新的讀取' })], count: 1, integrity: empty })
      }
      return json({ ok: false }, 404)
    }))
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await act(async () => { root?.render(<TopicClaims regionId="dom_1" title={title} stamp="2" />) })
    await tick()
    expect(el.textContent).toContain('新的讀取')
    await act(async () => { releaseFirst(json({ claims: [claim({ id: 'clm_old', text: '舊的讀取' })], count: 1, integrity: empty })); await new Promise((r) => setTimeout(r, 0)) })
    expect(el.textContent).toContain('新的讀取')
    expect(el.textContent).not.toContain('舊的讀取')
  })

  it('a correction sends the new text, and a stale version says so and reads again', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], act: () => json({ ok: false, error: 'stale_version', version: 2 }, 409) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await openMenu(el.querySelector('[data-testid="v85-claim"]'))
    await click(document.querySelector('[role="menuitem"][data-action="correct"]'))
    const box = el.querySelector<HTMLTextAreaElement>('[data-testid="v85-claim-text"]')
    expect(box?.value).toBe('成本降低 30%')
    await click([...el.querySelectorAll('button')].find((b) => b.textContent === '存成新版'))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ version: 1, text: '成本降低 30%' })
    await tick()
    expect(el.textContent).toContain('這條主張剛被改過')
    expect(calls.filter((c) => c.url.includes('/v1/claims?'))).toHaveLength(2)
  })

  it('keeps the earlier wording visible after a correction, read only when the evidence opens', async () => {
    const calls: Call[] = []
    stub(calls, {
      claims: [claim({ version: 2, text: '成本降低 25%', status: 'confirmed', support: [ev({ current: false, counted: null })], quote_only_count: 0 })],
      act: () => json({ versions: [
        { version: 1, text: '成本降低 30%', status: 'candidate', event: 'proposed', by: 'sai', at: '2026-11-07T00:00:00Z' },
        { version: 2, text: '成本降低 25%', status: 'confirmed', event: 'corrected', by: 'owner', at: '2026-11-08T00:00:00Z' },
      ] }),
    })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(calls.filter((c) => !c.url.includes('-check'))).toHaveLength(1)
    await click([...el.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    await tick()
    expect([...el.querySelectorAll('[data-testid="v85-claim-version"]')].map((p) => p.textContent)).toEqual([
      '第 1 版 · Sai 提出 · 11/7：成本降低 30%', '第 2 版 · 你更正 · 11/8：成本降低 25%'])
    expect(el.querySelector('[data-testid="v85-claim-evidence"]')?.textContent).toContain('寫給舊的寫法，不再計數')
  })

  it('names the duplicate and a bad transition in plain words', async () => {
    stub([], { claims: [claim({ status: 'archived' })], act: () => json({ ok: false, error: 'bad_transition' }, 409) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect([...el.querySelectorAll('[data-action]')].map((b) => b.textContent)).toEqual(['看證據（1）', '恢復'])
    await click(el.querySelector('[data-action="restore"]'))
    expect(el.textContent).toContain('這個動作不適用於它現在的狀態')
  })
})

describe('semantic support check', () => {
  it('without a model the send button is disabled and says where to add one', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], preview: preview({ ok: false, error: 'no_model', provider: null, models: [] }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-support-ask"]'))
    expect(el.querySelector('[data-testid="v85-support-nomodel"]')?.textContent).toContain('設定 → 模型')
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-support-go"]')?.disabled).toBe(true)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows provider, models, count and estimate; sends only after the Owner agrees, with the consent from the preview', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-support-ask"]'))
    const box = el.querySelector('[data-testid="v85-support-consent"]')
    expect(box?.textContent).toContain('1 段引文')
    expect(box?.textContent).toContain('qwen-a → qwen-b')
    expect(box?.textContent).toContain('2,100 token')
    expect(box?.textContent).toContain('Sai 沒有價格表')
    const go = el.querySelector<HTMLButtonElement>('[data-testid="v85-support-go"]')
    expect(go?.disabled).toBe(true)
    await click(el.querySelector('[data-testid="v85-support-agree"]'))
    expect(go?.disabled).toBe(false)
    await click(go)
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/support-check/jobs')
    expect(sent?.body).toEqual({ region_id: 'dom_1', consent: { purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], scope: 'sc1' } })
    expect(el.querySelector('[data-testid="v85-support-progress"]')?.textContent).toBe('第 1／1 次 · 已經過 0 秒')
    await poll()
    expect(el.querySelector('[data-testid="v85-support-progress"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-support-result"]')?.textContent).toContain('問了 1 段：支持 1。')
  })
})

it('names a local engine by its name in the check consent', async () => {
  stub([], { claims: [claim({})], preview: preview({ provider: 'local_openai_compatible', models: ['qwen2.5:7b'] }) })
  const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
  await click(el.querySelector('[data-testid="v85-support-ask"]'))
  const box = el.querySelector('[data-testid="v85-support-consent"]')
  expect(box?.querySelector('p')?.textContent).toContain('qwen2.5:7b（本機）')
  expect(box?.querySelector('label')?.textContent).toContain('我同意把上面寫的內容送給 qwen2.5:7b（本機）')
})

describe('contradictions', () => {
  const counter = ev({ id: 'e2', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'numbers',
    ref: { source_id: 'b', segment_id: null, quote: '成本增加 10%', independence_key: 'b', source_rev: null, context: '去年的報告說：成本增加 10%。', origin: 'contradiction' } })

  it('lists each undecided contradiction with both quotes, and nothing the Owner already decided', async () => {
    stub([], { claims: [
      claim({ counter: [counter], counter_count: 1, conditions: ['如果流程標準化'] }),
      claim({ id: 'clm_2', status: 'confirmed', review: 'none', counter: [counter], counter_count: 1 }),
      claim({ id: 'clm_3', counter: [ev({ id: 'e3', side: 'counter', counted: null, model: 'qwen/qwen-a', support_label: 'NEUTRAL' })] }),
    ] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const rows = el.querySelectorAll('[data-testid="v85-contradiction"]')
    expect(rows).toHaveLength(1)
    expect(rows[0].textContent).toContain('成立條件：如果流程標準化')
    const quotes = [...rows[0].querySelectorAll('[data-testid="v85-claim-evidence"]')].map((q) => q.textContent)
    expect(quotes[0]).toContain('SPEC.yaml · 來源版本 abcdef12「成本降低 30%」')
    expect(quotes[1]).toContain('去年的報告.md「成本增加 10%」')
    expect(quotes[1]).toContain('反例')
    expect(rows[0].querySelector('[data-testid="v85-contradiction-by"]')?.textContent).toBe('本機比對：數字不同')
    expect(rows[0].querySelector('[data-testid="v85-contradiction-context"]')?.textContent).toBe('原文：去年的報告說：成本增加 10%。')
    expect(rows[0].textContent).toContain('我不替你選邊')
  })

  it('a claim\u2019s own quote counted as 反例 is listed on the other side, so 反例 n lists n quotes', async () => {
    const own = ev({ id: 'e9', side: 'support', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'negation',
      ref: { source_id: 'c', segment_id: null, quote: '成本沒有降低', independence_key: 'c', source_rev: null, origin: 'essence' } })
    stub([], { claims: [claim({ support: [ev({}), own], counter_count: 1, quote_only_count: 1 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const row = el.querySelector('[data-testid="v85-contradiction"]')
    expect(row?.textContent).toContain('反例 1')
    const quotes = [...row!.querySelectorAll('[data-testid="v85-claim-evidence"]')].map((q) => q.textContent ?? '')
    expect(quotes).toHaveLength(2)
    expect(quotes[0]).toContain('「成本降低 30%」')
    expect(quotes[1]).toContain('「成本沒有降低」')
    expect(row?.querySelector('[data-testid="v85-contradiction-by"]')?.textContent).toBe('本機比對：否定')
  })

  it('an empty side of a contradiction reads as a note, not as a claim', async () => {
    stub([], { claims: [claim({ support: [], counter: [ev({ id: 'e2', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED' })], counter_count: 1 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const none = el.querySelector('[data-testid="v85-contradiction"] [data-testid="v85-contradiction-none"]')
    expect(none?.tagName).toBe('EM')
    expect(none?.textContent).toBe('沒有。')
  })

  it('with no claim there is no contradiction block at all', async () => {
    stub([], { claims: [] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-contradictions"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-contra-ask"]')).toBeNull()
  })

  it('the Owner decides: the claim holds, the version goes with it, and the entry leaves the block', async () => {
    const calls: Call[] = []
    stub(calls, {
      claims: [claim({ status: 'confirmed', review: 'disputed', version: 3, counter: [counter], counter_count: 1 })],
      act: () => json({ claim: claim({ status: 'confirmed', review: 'none', version: 4, counter: [counter], counter_count: 1 }) }),
    })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const row = el.querySelector('[data-testid="v85-contradiction"]')
    expect([...row!.querySelectorAll('[data-action]')].map((b) => b.textContent)).toEqual(['主張成立', '主張不成立'])
    await click(row?.querySelector('[data-action="confirm"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/confirm')
    expect(sent?.body).toEqual({ version: 3 })
    expect(el.querySelector('[data-testid="v85-contradiction"]')).toBeNull()
  })

  it('a model is asked about contradictions only after the Owner agrees to the preview', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], preview: preview({ evidence: 2 }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(calls.filter((c) => c.url.includes('contradiction-check')).map((c) => c.method)).toEqual(['GET'])
    await click(el.querySelector('[data-testid="v85-contra-ask"]'))
    expect(calls.filter((c) => c.url.includes('contradiction-check')).map((c) => c.method)).toEqual(['GET', 'GET'])
    expect(el.querySelector('[data-testid="v85-contra-consent"]')?.textContent).toContain('2 組「主張和另一份來源的引文」')
    await click(el.querySelector('[data-testid="v85-contra-agree"]'))
    await click(el.querySelector('[data-testid="v85-contra-go"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/contradiction-check/jobs')
    expect(sent?.body).toEqual({ region_id: 'dom_1', consent: { purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], scope: 'sc1' } })
    await poll()
    expect(el.querySelector('[data-testid="v85-contra-result"]')?.textContent).toContain('問了 1 組')
  })
})

describe('check buttons, progress and the kept result', () => {
  it('each button names its count and says what it asks the model', async () => {
    stub([], { claims: [claim({})], preview: preview({ evidence: 3 }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-support-ask"]')?.textContent).toBe('檢查語意支持（3 段）')
    expect(el.querySelector('[data-testid="v85-support-explain"]')?.textContent).toBe('問模型：引文的意思有沒有支持這句主張。')
    expect(el.querySelector('[data-testid="v85-contra-ask"]')?.textContent).toBe('找可能的矛盾（3 組）')
    expect(el.querySelector('[data-testid="v85-contra-explain"]')?.textContent).toBe('問模型：另一份來源有沒有說相反的話。')
  })

  it('with nothing to check the button is grey, says 都檢查過了 and opens no consent', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({ quote_only_count: 0 })], preview: preview({ ok: false, error: 'nothing_to_check', evidence: 0 }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const ask = el.querySelector<HTMLButtonElement>('[data-testid="v85-support-ask"]')
    expect(ask?.textContent).toBe('都檢查過了')
    expect(ask?.disabled).toBe(true)
    await act(async () => { ask?.click() })
    expect(el.querySelector('[data-testid="v85-support-consent"]')).toBeNull()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('a running job shows a progress bar, call n of N and the seconds so far, also after a reload', async () => {
    stub([], { claims: [claim({})], running: job({ done: 1, total: 3, elapsed_s: 4 }), status: job({ done: 2, total: 3, elapsed_s: 5 }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const bar = el.querySelector('[data-testid="v85-support-progress"]')
    expect(bar?.textContent).toBe('第 2／3 次 · 已經過 4 秒')
    expect(bar?.querySelector('progress')?.getAttribute('value')).toBe('1')
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-support-ask"]')?.disabled).toBe(true)
    await poll()
    expect(el.querySelector('[data-testid="v85-support-progress"]')?.textContent).toBe('第 3／3 次 · 已經過 5 秒')
  })

  it('the last check is read back on load: when, how many, each result and its claim; a row scrolls to the claim and flashes it', async () => {
    const last = record({ asked: 3, labelled: 2, results: [
      { claim_id: 'clm_1', text: '成本降低 30%', quote: 'q', model_label: 'ENTAILED', outcome: 'supports' },
      { claim_id: 'clm_2', text: '流程要標準化', quote: 'q', model_label: 'NEUTRAL', outcome: 'unclear' },
      { claim_id: 'clm_2', text: '流程要標準化', quote: 'q2', model_label: null, outcome: 'no_answer' },
    ] })
    stub([], { claims: [claim({}), claim({ id: 'clm_2', text: '流程要標準化' })], last: { support: last } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const box = el.querySelector('[data-testid="v85-support-result"]')
    const at = new Date('2026-11-14T07:05:00Z')
    expect(box?.querySelector('[data-testid="v85-support-last"]')?.textContent).toBe(
      `上次檢查：11/14 ${String(at.getHours()).padStart(2, '0')}:05。問了 3 段：支持 1、資訊不足 1、模型沒有回答 1。`)
    const rows = [...box!.querySelectorAll('[data-testid="v85-support-row"]')]
    expect(rows.map((r) => r.textContent)).toEqual(['支持成本降低 30%', '資訊不足流程要標準化', '模型沒有回答流程要標準化'])
    const card = el.querySelector<HTMLElement>('[data-testid="v85-claim"][data-claim-id="clm_2"]')
    const scrolled = vi.fn()
    card!.scrollIntoView = scrolled
    await click(rows[1])
    expect(scrolled).toHaveBeenCalled()
    expect(card?.classList.contains('flash')).toBe(true)
  })

  it('a contradiction check that found nothing says so', async () => {
    stub([], { claims: [claim({})], last: { contradiction: record({ kind: 'contradictions', results: [
      { claim_id: 'clm_1', text: '成本降低 30%', quote: 'q', model_label: 'NEUTRAL', outcome: 'unclear' }] }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-contra-none-found"]')?.textContent).toBe('沒有找到矛盾。')
    expect(el.querySelector('[data-testid="v85-contra-last"]')?.textContent).toContain('問了 1 組：資訊不足 1。')
  })

  it('a job the runtime forgot (404 after a restart) stops the progress and reads the check again', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], running: job({ done: 1, total: 3 }), statusCode: 404 })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-support-progress"]')).not.toBeNull()
    const reads = () => calls.filter((c) => c.method === 'GET' && c.url.includes('support-check?')).length
    const before = reads()
    await poll()
    expect(el.querySelector('[data-testid="v85-support-progress"]')).toBeNull()
    expect(reads()).toBe(before + 1)
    expect(calls.filter((c) => c.url.includes('/jobs/'))).toHaveLength(1)
  })

  it.each([500, 401, 502])('a poll answered %i stops: no more polls, one error line, the button works again', async (code) => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], running: job({ done: 1, total: 3 }), statusCode: code })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-support-ask"]')?.disabled).toBe(true)
    await poll()
    await poll()
    expect(calls.filter((c) => c.url.includes('/jobs/'))).toHaveLength(1)
    expect(el.querySelector('[data-testid="v85-support-progress"]')).toBeNull()
    const alerts = [...el.querySelectorAll('[data-testid="v85-support-box"] [role="alert"]')].map((a) => a.textContent)
    expect(alerts).toEqual(['沒有完成檢查。請再試一次。'])
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-support-ask"]')?.disabled).toBe(false)
  })

  it('a poll that cannot reach the runtime tries again', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], running: job({ done: 1, total: 3 }) })
    const real = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes('/jobs/')) { calls.push({ method: 'GET', url: String(input), body: null }); throw new TypeError('Failed to fetch') }
      return real(input, init)
    }))
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await poll()
    await poll()
    expect(calls.filter((c) => c.url.includes('/jobs/'))).toHaveLength(2)
    expect(el.querySelector('[data-testid="v85-support-progress"]')).not.toBeNull()
  })

  it('a job that failed after writing some answers shows one line: where it stopped', async () => {
    const failed = record({ error: 'provider_error', calls: 2, planned_calls: 3 })
    stub([], { claims: [claim({})], running: job({ done: 1, total: 3 }), status: job({ state: 'failed', done: 2, total: 3, error: 'model_failed', check: failed }), last: { support: failed } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await poll()
    const alerts = [...el.querySelectorAll('[data-testid="v85-support-box"] [role="alert"]')].map((a) => a.textContent)
    expect(alerts).toEqual(['這次檢查在第 2／3 次呼叫失敗，停在那裡。前面的結果已經寫入。'])
  })

  it('a running check has a 取消 button: the runtime stops it and the kept result says how many calls were asked', async () => {
    const calls: Call[] = []
    const cancelled = record({ cancelled: true, calls: 1, planned_calls: 3 })
    stub(calls, { claims: [claim({})], running: job({ done: 1, total: 3 }), status: job({ state: 'cancelled', done: 1, total: 3, check: cancelled }), last: { support: cancelled } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const stop = el.querySelector<HTMLButtonElement>('[data-testid="v85-support-box"] [data-testid="v85-support-stop"]')
    expect(stop?.textContent).toBe('取消')
    await click(stop)
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.url)).toEqual([expect.stringContaining('/v1/claims/support-check/jobs/j1/cancel')])
    expect(el.querySelector('[data-testid="v85-support-progress"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-support-cancelled"]')?.textContent).toBe('這次檢查已取消：問了 1／3 次，結果已經寫入。其餘沒有送出。')
    expect(el.querySelector('[data-testid="v85-support-result"]')?.textContent).toContain('問了 1 段：支持 1。')
    expect(el.querySelector('[data-testid="v85-support-box"] [role="alert"]')).toBeNull()
  })

  it('a cancel answered 404 (the runtime forgot the job) clears the progress and does not say the check still runs', async () => {
    stub([], { claims: [claim({})], running: job({ done: 1, total: 3 }), statusCode: 404 })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-support-box"] [data-testid="v85-support-stop"]'))
    expect(el.querySelector('[data-testid="v85-support-progress"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-support-box"] [role="alert"]')).toBeNull()
  })

  it('a check that failed on its first call says the labels stay as they were', async () => {
    stub([], { claims: [claim({})], last: { support: record({ error: 'provider_error', calls: 1, planned_calls: 2, asked: 0, labelled: 0, results: [] }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const alerts = [...el.querySelectorAll('[data-testid="v85-support-box"] [role="alert"]')].map((a) => a.textContent)
    expect(alerts).toEqual(['模型沒有回答，標籤維持原樣。可以稍後再試。'])
  })

  it('a check that stopped on a failed call says where it stopped', async () => {
    stub([], { claims: [claim({})], last: { support: record({ error: 'provider_error', calls: 2, planned_calls: 3 }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-support-result"]')?.textContent).toContain('第 2／3 次呼叫失敗')
  })

  it('a quote that will not be asked again says why', async () => {
    stub([], { claims: [claim({ quote_only_count: 0, mismatch_count: 2, support: [
      ev({ id: 'm1', counted: 'mismatch', support_label: 'NEUTRAL', model: 'mock/m', model_label: 'NEUTRAL' }),
      ev({ id: 'm2', counted: 'mismatch', support_label: 'NEUTRAL', set_by: 'negation', ref: { source_id: 'b', segment_id: null, quote: '成本沒有降低', independence_key: 'b', source_rev: null, origin: 'essence' } }),
    ] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click([...el.querySelectorAll('[data-testid="v85-claim"] button')].find((b) => b.textContent?.startsWith('看證據')))
    const notes = [...el.querySelectorAll('[data-testid="v85-claim"] [data-testid="v85-claim-evidence"] em')].map((n) => n.textContent)
    expect(notes[0]).toContain('模型說資訊不足，不會再問')
    expect(notes[1]).toContain('本機比對已有結論，不會再問模型')
  })
})

describe('region record on a language switch', () => {
  afterEach(async () => { await setAppLocale('zh-TW') })

  it('shows the English empty state for claims and no block for versions', async () => {
    await setAppLocale('en')
    stub([])
    const el = await draw(<><SummaryVersions regionId="dom_edge" language="en" /><TopicClaims regionId={null} title={title} /></>)
    expect(el.querySelector('[data-testid="v85-versions"]')).toBeNull()
    expect(el.textContent).toContain('This region has no claims yet.')
  })
})
