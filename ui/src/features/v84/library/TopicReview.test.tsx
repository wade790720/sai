/**
 * @vitest-environment happy-dom
 *
 * The topic page's versions and claims on stubbed runtime answers. No model is called: the semantic check is a
 * stubbed POST that only an Owner click after the consent sends.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { ClaimEvidenceView, SupportCheckPreview, TopicClaim } from '../../../lib/runtimeApi'
import { SummaryVersions, TopicClaims } from './TopicReview'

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

function stub(calls: Call[], opts: { claims?: TopicClaim[]; act?: (url: string) => ReturnType<typeof json>; preview?: SupportCheckPreview; versions?: unknown[] } = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/versions/')) return json({ versions: opts.versions ?? [] })
    if (/\/v1\/claims\/(support|contradiction)-check/.test(url) && method === 'GET') return json({ preview: opts.preview ?? preview() })
    if (/\/v1\/claims\/(support|contradiction)-check/.test(url)) return json({ ok: true, provider: 'qwen', model: 'qwen-a', asked: 1, labelled: 1, claims: [] })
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
const title = (id: string) => (id === 'a' ? 'SPEC.yaml' : id)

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
    expect(el.textContent).toContain('還沒有版本')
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

  it('opening the page reads claims only: no support check, no preview, no model request', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})] })
    await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(calls.map((c) => `${c.method} ${c.url.replace(/^.*\/v1/, '/v1')}`)).toEqual(['GET /v1/claims?region_id=dom_1'])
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
      claims: [claim({ status: 'confirmed', review: 'disputed', version: 3 })],
      act: () => json({ claim: claim({ status: 'confirmed', review: 'none', version: 4 }) }),
    })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')
    expect(card?.getAttribute('data-review')).toBe('disputed')
    expect(card?.classList.contains('red')).toBe(true)
    expect([...card!.querySelectorAll('[data-action]')].map((b) => b.textContent)).toEqual(['仍然成立', '更正', '拒絕', '停用', '收起'])
    await click(card?.querySelector('[data-action="confirm"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/confirm')
    expect(sent?.body).toEqual({ version: 3 })
    expect(el.querySelector('[data-testid="v85-claim"]')?.getAttribute('data-review')).toBe('none')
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
    await click(el.querySelector('[data-action="correct"]'))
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
    expect(calls).toHaveLength(1)
    await click([...el.querySelectorAll('button')].find((b) => b.textContent?.startsWith('看證據')))
    await tick()
    expect([...el.querySelectorAll('[data-testid="v85-claim-version"]')].map((p) => p.textContent)).toEqual([
      '第 1 版 · Sai 提出 · 11/7：成本降低 30%', '第 2 版 · 你更正 · 11/8：成本降低 25%'])
    expect(el.querySelector('[data-testid="v85-claim-evidence"]')?.textContent).toContain('寫給舊的寫法，不再計數')
  })

  it('names the duplicate and a bad transition in plain words', async () => {
    stub([], { claims: [claim({ status: 'archived' })], act: () => json({ ok: false, error: 'bad_transition' }, 409) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect([...el.querySelectorAll('[data-action]')].map((b) => b.textContent)).toEqual(['恢復'])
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
    expect(sent?.body).toEqual({ region_id: 'dom_1', consent: { purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], scope: 'sc1' } })
    await tick()
    expect(el.querySelector('[data-testid="v85-support-done"]')?.textContent).toBe('用 qwen/qwen-a 檢查了 1 段引文，1 段有結果。')
  })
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
    expect(quotes[1]).toContain('b「成本增加 10%」')
    expect(quotes[1]).toContain('反例')
    expect(rows[0].querySelector('[data-testid="v85-contradiction-by"]')?.textContent).toBe('本機比對：數字不同')
    expect(rows[0].querySelector('[data-testid="v85-contradiction-context"]')?.textContent).toBe('原文：去年的報告說：成本增加 10%。')
    expect(rows[0].textContent).toContain('我不替你選邊')
  })

  it('with nothing to decide the block is a real empty state', async () => {
    stub([], { claims: [] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-contradictions"]')?.textContent).toContain('沒有待你決定的矛盾')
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
    expect(calls.some((c) => c.url.includes('contradiction-check'))).toBe(false)
    await click(el.querySelector('[data-testid="v85-contra-ask"]'))
    expect(calls.filter((c) => c.url.includes('contradiction-check')).map((c) => c.method)).toEqual(['GET'])
    expect(el.querySelector('[data-testid="v85-contra-consent"]')?.textContent).toContain('2 組「主張和另一份來源的引文」')
    await click(el.querySelector('[data-testid="v85-contra-agree"]'))
    await click(el.querySelector('[data-testid="v85-contra-go"]'))
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/contradiction-check')
    expect(sent?.body).toEqual({ region_id: 'dom_1', consent: { purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], scope: 'sc1' } })
    await tick()
    expect(el.querySelector('[data-testid="v85-contra-done"]')?.textContent).toBe('用 qwen/qwen-a 檢查了 1 組，1 組有結果。')
  })
})

describe('region record on a language switch', () => {
  afterEach(async () => { await setAppLocale('zh-TW') })

  it('shows English empty states for versions and claims', async () => {
    await setAppLocale('en')
    stub([])
    const el = await draw(<><SummaryVersions regionId="dom_edge" language="en" /><TopicClaims regionId={null} title={title} /></>)
    expect(el.textContent).toContain('No version yet.')
    expect(el.textContent).toContain('This region has no claims yet.')
  })
})
