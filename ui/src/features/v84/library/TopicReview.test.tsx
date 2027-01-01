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
  ok: true, error: null, purpose: 'library_understand', provider: 'qwen', models: ['qwen-a', 'qwen-b'], evidence: 1, asked_again: 0, held_back: 0, calls: 1,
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
  /** A press on send is refused with this code. */
  refused?: string
  preview?: SupportCheckPreview
  versions?: unknown[]
  last?: Partial<Record<'support' | 'contradiction', ClaimCheckRecord>>
  running?: ClaimCheckJob
  status?: ClaimCheckJob
  statusCode?: number
  /** Another program holds the import record: no check can be planned. */
  held?: boolean
  /** Claims of the region that an import record Sai cannot read hides. */
  hidden?: number
}

function stub(calls: Call[], opts: StubOpts = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/versions/')) return json({ versions: opts.versions ?? [] })
    const check = /\/v1\/claims\/(support|contradiction)-check/.exec(url)
    if (check && opts.held) return json({ ok: false, error: 'collection_busy', message: 'x', file: 'col_1.json', files: ['col_1.json'] }, 503)
    if (check && url.includes('/jobs/') && opts.statusCode) return json({ ok: false, error: 'not_found' }, opts.statusCode)
    if (check && url.includes('/jobs/')) return json({ ok: true, job: opts.status ?? job({ state: 'done', done: 1, check: record({ kind: check[1] === 'support' ? 'support' : 'contradictions' }) }) })
    if (check && url.includes('/jobs') && opts.refused) return json({ ok: false, error: opts.refused }, 409)
    if (check && url.includes('/jobs')) return json({ ok: true, job: job() }, 202)
    if (check && method === 'GET') {
      const kind = check[1] as 'support' | 'contradiction'
      const ran = calls.some((c) => c.url.includes(`${kind}-check/jobs/`))
      const last = opts.last?.[kind] ?? (ran ? record({ kind: kind === 'support' ? 'support' : 'contradictions' }) : null)
      return json({ ok: true, preview: opts.preview ?? preview(), last, job: kind === 'support' && !ran ? opts.running ?? null : null })
    }
    if (url.includes('/v1/claims?')) return json({ claims: [...(opts.claims ?? [])], count: 0, integrity: { skipped_lines: 0, duplicate_ops: 0, invalid_ops: 0 }, hidden: opts.hidden ?? 0 })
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
const details = (card: Element | null | undefined) => card?.querySelector<HTMLButtonElement>('[data-action="evidence"]')
/** Opens the claim's 詳細資料 and the menu in it. */
const openMenu = async (card: Element | null | undefined) => {
  if (details(card)?.getAttribute('aria-expanded') === 'false') await click(details(card))
  await click(card?.querySelector('[data-testid="v85-claim-menu"]'))
  return [...document.querySelectorAll('[role="menuitem"]')].map((b) => b.textContent)
}
const poll = () => act(async () => { await new Promise((r) => setTimeout(r, 1100)) })

describe('summary versions', () => {
  it('shows one version without a diff, and the diff and reason of the chosen version when there are more', async () => {
    stub([], { versions: [{ id: 'v1', n: 1, text: '甲乙', why: 'first', source_ids: [], at: '2026-11-01T00:00:00Z' }] })
    let el = await draw(<SummaryVersions regionId="dom_edge" language="zh-TW" />)
    expect(el.querySelector('[data-testid="v85-version-diff"]')).toBeNull()
    expect(el.textContent).toContain('第一次整理')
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

  it('a version that is not shown leaves a gap, and the next one is compared with the one before it', async () => {
    const version = (n: number, text: string) => ({ id: `v${n}`, n, text, why: 'regenerated', source_ids: [], at: `2026-11-0${n}T00:00:00Z` })
    stub([], { versions: [version(2, '甲乙'), version(4, '甲丙')] })
    const el = await draw(<SummaryVersions regionId="dom_edge" language="zh-TW" />)
    expect(el.querySelector('[data-testid="v85-version"][aria-pressed="true"]')?.textContent).toContain('第 4 版')
    expect(el.textContent).toContain('第 2 → 4 版')
    expect(el.querySelector('[data-testid="v85-version-diff"] del')?.textContent).toBe('乙')
    await click(el.querySelectorAll('[data-testid="v85-version"]')[0])
    expect(el.querySelector('[data-testid="v85-version-diff"]')).toBeNull()
    expect(el.querySelector('.why')?.textContent).toBe('你再做了一次。')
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

  it('shows a claim as one sentence, the book it is from and 不對; how it was checked stays in 詳細資料', async () => {
    stub([], { claims: [claim({ support_count: 1, quote_only_count: 2, mismatch_count: 3, counter_count: 4, conditions: ['如果流程標準化'], support: [ev({ counted: 'mismatch', set_by: 'condition' })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')!
    expect(card.textContent).toBe('成本降低 30%整理自《SPEC.yaml》不對詳細資料')
    await click(details(card))
    const text = (k: string) => card.querySelector(`[data-testid="v85-claim-${k}"]`)?.textContent
    expect([text('support'), text('quote_only'), text('mismatch'), text('counter')]).toEqual(
      ['支持 1', '引文對得上、還沒檢查意思 2', '引文和主張不完全一致 3', '反例 4'])
    const shown = card.querySelector('[data-testid="v85-claim-details"]')!.textContent
    for (const part of ['成立條件：如果流程標準化', 'SPEC.yaml · 來源版本 abcdef12', '本機比對已有結論，不會再問模型', 'Sai 從來源整理的 · 第 1 版']) expect(shown).toContain(part)
  })

  it('no claim of any kind has a confirm button, on the region page or in the Library', async () => {
    const claims = [claim({}), claim({ id: 'clm_2', mismatch_count: 1, quote_only_count: 0 }), claim({ id: 'clm_3', counter_count: 1 }), claim({ id: 'clm_4', status: 'confirmed', review: 'disputed', counter_count: 1 })]
    stub([], { claims })
    const el = await draw(<><TopicClaims regionId="dom_1" title={title} /><LibraryClaims title={title} /></>)
    const cards = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    expect(cards).toHaveLength(8)
    for (const card of cards) {
      expect([...card.querySelectorAll('.opts > button')].map((b) => b.textContent)).toEqual(['不對', '詳細資料'])
      const menu = await openMenu(card)
      expect(menu).toEqual(card.getAttribute('data-status') === 'candidate' ? ['更正', '收起'] : ['更正', '停用', '收起'])
      await click(card.querySelector('[data-testid="v85-claim-menu"]'))
    }
    expect(el.querySelector('[data-action="confirm"]')).toBeNull()
  })

  it('says so when a model read the quotes and none of them says the claim', async () => {
    stub([], { claims: [claim({ quote_only_count: 0, mismatch_count: 1, support: [ev({ counted: 'mismatch', model: 'm', model_label: 'NEUTRAL' })] }),
      claim({ id: 'clm_2', quote_only_count: 0, mismatch_count: 1, support: [ev({ counted: 'mismatch', set_by: 'condition' })] }),
      claim({ id: 'clm_3', quote_only_count: 0, mismatch_count: 1, support: [ev({ counted: 'mismatch', set_by: 'source', model: 'm', model_label: 'ENTAILED' })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect([...el.querySelectorAll('[data-testid="v85-claim"]')].map((c) => c.querySelector('[data-testid="v85-claim-not-in-quotes"]')?.textContent))
      .toEqual(['模型讀過引文和前後的原文，原文沒有完全這樣說。', undefined, undefined])
    const last = el.querySelector('[data-claim-id="clm_3"]')!
    await click(details(last))
    expect(last.textContent).toContain('模型說支持，但來源裡找不到這段引文，所以不算支持')
  })

  it('names every book once and never an internal id', async () => {
    const at = (id: string, source_id: string) => ev({ id, ref: { source_id, segment_id: null, quote: 'q', independence_key: source_id, source_rev: null, origin: 'essence' } })
    stub([], { claims: [claim({ support: [at('1', 'source.ingest.gone'), at('2', 'a'), at('3', 'b'), at('4', 'a')] }), claim({ id: 'clm_2', support: [at('5', 'source.ingest.gone')] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect([...el.querySelectorAll('[data-testid="v85-claim"]')].map((c) => c.querySelector('[data-testid="v85-claim-origin"]')?.textContent))
      .toEqual(['整理自《SPEC.yaml》、《去年的報告.md》', undefined])
  })

  it('shows the source version hash only in developer mode', async () => {
    vi.stubEnv('MODE', 'prd')
    vi.resetModules()
    await import('../../../i18n')
    const prd = await import('./TopicReview')
    stub([], { claims: [claim({ support_count: 1 })] })
    const el = await draw(<prd.TopicClaims regionId="dom_1" title={title} />)
    await click(details(el))
    const quote = el.querySelector('[data-testid="v85-claim-evidence"]')
    expect(quote?.textContent).toContain('SPEC.yaml')
    expect(quote?.textContent).not.toContain('abcdef12')
  })

  it("lists a claim's own quote counted as 反例 on the counter side, so the sides match the counts", async () => {
    const own = ev({ id: 'e9', side: 'support', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'model',
      ref: { source_id: 'c', segment_id: null, quote: '成本沒有降低', independence_key: 'c', source_rev: null, origin: 'essence' } })
    stub([], { claims: [claim({ support: [ev({}), own], counter_count: 1, quote_only_count: 1 }),
      claim({ id: 'clm_2', text: '另一條', support: [ev({ id: 'e5' })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [card, plain] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    await click(details(card))
    expect(card.querySelector('[data-testid="v85-claim-counter"]')?.textContent).toBe('反例 1')
    const [supportSide, counterSide] = card.querySelector('.lwhy')!.textContent!.split('反例這一側')
    expect(supportSide).toContain('「成本降低 30%」')
    expect(supportSide).not.toContain('成本沒有降低')
    expect(counterSide).toContain('「成本沒有降低」')
    expect(counterSide).not.toContain('沒有。')
    const counterQuotes = [...card.querySelectorAll('[data-testid="v85-claim-evidence"][data-counted="counter"]')]
    expect(counterQuotes).toHaveLength(1)
    await click(details(plain))
    expect(plain.querySelector('.lwhy')!.textContent!.split('反例這一側')[1]).toContain('沒有。')
  })

  it('groups counted counters from one source into one row, so the rows on the counter side equal 反例 n', async () => {
    const ref = (quote: string) => ({ source_id: 'c', segment_id: null, quote, independence_key: 'c', source_rev: null, origin: 'contradiction' })
    const one = ev({ id: 'e7', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'model', ref: ref('成本沒有降低') })
    const two = ev({ id: 'e8', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'model', ref: ref('成本反而上升') })
    stub([], { claims: [claim({ counter: [one, two], counter_count: 1 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const card = el.querySelector('[data-testid="v85-claim"]')!
    await click(details(card))
    expect(card.querySelector('[data-testid="v85-claim-counter"]')?.textContent).toBe('反例 1')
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
    await click(details(card))
    expect(card?.querySelector('[data-testid="v85-claim-support"]')?.textContent).toBe('支持 1')
    expect(card?.querySelector('[data-testid="v85-claim-quote_only"]')?.textContent).toBe('引文對得上、還沒檢查意思 2')
    const marks = [...card!.querySelectorAll('[data-testid="v85-claim-freshness"]')].map((n) => n.textContent)
    expect(marks).toEqual(reasons.map(([, label]) => `待複核 · ${label}`))
  })

  it('shows 未知 for an empty source revision and does not call it 待複核', async () => {
    stub([], { claims: [claim({ support: [ev({ source_check: { state: 'unknown', reason: null }, ref: { source_id: 'a', segment_id: null, quote: '成本降低 30%', independence_key: 'a', source_rev: null, origin: 'essence' } })] })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(details(el))
    const mark = el.querySelector('[data-testid="v85-claim-freshness"]')
    expect(mark?.textContent).toBe('未知')
    expect(el.textContent).not.toContain('待複核')
  })

  it('不對 sends the version the person saw, and the sentence leaves the page with a word about it', async () => {
    const calls: Call[] = []
    const claims = [claim({ version: 2 }), claim({ id: 'clm_2', text: '另一條' })]
    stub(calls, { claims, act: () => { claims.shift(); return json({ claim: claim({ status: 'rejected', version: 3 }) }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-claims"] h3')?.textContent).toBe('主張（2 條）')
    await click(el.querySelector('[data-testid="v85-claim"] [data-action="reject"]'))
    await tick()
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/reject')
    expect(sent?.body).toEqual({ version: 2 })
    expect([...el.querySelectorAll('[data-testid="v85-claim"] > p')].map((p) => p.textContent)).toEqual(['另一條'])
    expect(el.querySelector('[data-testid="v85-claims"] h3')?.textContent).toBe('主張（1 條）')
    expect(el.querySelector('[data-testid="v85-claims-removed"][role="status"]')?.textContent).toBe('已拿掉：「成本降低 30%」')
  })

  it('shows one claim for every wording of it, names each book, and lists the wordings in 詳細資料', async () => {
    const other = ev({ id: 'e2', ref: { source_id: 'b', segment_id: null, quote: 'q', independence_key: 'b', source_rev: null, origin: 'essence' } })
    stub([], { claims: [
      claim({ id: 'clm_1', text: '甲' }),
      claim({ id: 'clm_2', text: '甲二', fold_into: 'clm_1', at: '2026-11-09T00:00:00Z', support: [other] }),
    ] })
    const el = await draw(<LibraryClaims title={title} />)
    expect(el.querySelectorAll('[data-testid="v85-claim"]')).toHaveLength(1)
    expect(el.querySelector('h3')?.textContent).toBe('檔案庫的主張（1 條）')
    expect(el.querySelector('[data-testid="v85-claim-origin"]')?.textContent).toBe('整理自《SPEC.yaml》、《去年的報告.md》')
    expect(el.textContent).not.toContain('甲二')
    await click(details(el))
    const wordings = el.querySelector('[data-testid="v85-claim-wordings"]')
    expect(wordings?.querySelectorAll('[data-testid="v85-claim"]')).toHaveLength(1)
    expect(wordings?.textContent).toContain('甲二')
  })

  it('a merged claim says how many wordings it stands for, before 不對 takes them all away, also in the question', async () => {
    const question = { said: 'e1', against: 'e1', at: '2026-11-08T00:00:00Z' }
    stub([], { claims: [claim({ text: '甲', question }), claim({ id: 'clm_2', text: '甲二', fold_into: 'clm_1' }), claim({ id: 'clm_3', text: '乙' })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [merged, plain] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    expect(merged.querySelector('[data-testid="v85-claim-more-wordings"]')?.textContent).toBe('還有 1 種寫法')
    expect(plain.querySelector('[data-testid="v85-claim-more-wordings"]')).toBeNull()
    const label = (at: Element | null) => at?.querySelector('[data-action="reject"]')?.textContent
    expect([merged, plain, el.querySelector('[data-testid="v85-contradiction"]')].map(label)).toEqual(['不對，2 種寫法都拿掉', '不對', '不對，2 種寫法都拿掉'])
  })

  it('不是同一個意思 on a wording splits it into its own card and moves the focus there', async () => {
    const calls: Call[] = []
    const claims = [claim({ text: '甲' }), claim({ id: 'clm_2', text: '甲二', version: 3, fold_into: 'clm_1' })]
    stub(calls, { claims, act: () => { claims[1] = { ...claims[1], fold_into: null }; return json({ claim: claims[1] }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-action="split"]')).toBeNull()
    await click(details(el))
    const wording = el.querySelector('[data-testid="v85-claim-wordings"] [data-testid="v85-claim"]')
    expect([...wording!.querySelectorAll('.opts button')].map((b) => b.textContent)).toEqual(['不對', '不是同一個意思', '詳細資料'])
    await click(wording!.querySelector('[data-action="split"]'))
    await tick()
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_2/split')
    expect(sent?.body).toEqual({ version: 3 })
    expect(el.querySelector('[data-testid="v85-claims"] h3')?.textContent).toBe('主張（2 條）')
    expect(document.activeElement?.getAttribute('data-claim-id')).toBe('clm_2')
  })

  it('after 不對 the focus is on the next claim, and on the heading when none follows', async () => {
    const claims = [claim({ text: '甲' }), claim({ id: 'clm_2', text: '乙' })]
    stub([], { claims, act: () => json({ claim: { ...claims.shift(), status: 'rejected' } }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-claim"] [data-action="reject"]'))
    await tick()
    expect(document.activeElement?.getAttribute('data-claim-id')).toBe('clm_2')
    await click(el.querySelector('[data-testid="v85-claim"] [data-action="reject"]'))
    await tick()
    expect(document.activeElement?.textContent).toBe('主張')
  })

  it('the Library list shows the first claims and opens the rest on 看全部, with the number in the heading', async () => {
    stub([], { claims: [...['甲', '乙', '丙', '丁', '戊'].map((text, i) => claim({ id: `clm_${i}`, text })), claim({ id: 'clm_9', text: '戊二', fold_into: 'clm_4' })] })
    const el = await draw(<LibraryClaims title={title} limit={3} />)
    const texts = () => [...el.querySelectorAll('[data-testid="v85-claim"] > p')].map((p) => p.textContent)
    expect(texts()).toEqual(['甲', '乙', '丙'])
    const more = el.querySelector('[data-testid="v85-library-claims-more"]')
    expect(more?.textContent).toBe('看全部 5 條')
    expect(el.querySelector('h3')?.textContent).toBe('檔案庫的主張（5 條）')
    await click(more)
    expect(texts()).toEqual(['甲', '乙', '丙', '丁', '戊'])
    expect(more?.textContent).toBe('收起')
  })

  it('the count row shows only counts above 0 and is gone when all four are 0', async () => {
    stub([], { claims: [claim({ quote_only_count: 2, counter_count: 1 }), claim({ id: 'clm_2', quote_only_count: 0 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [some, none] = [...el.querySelectorAll('[data-testid="v85-claim"]')]
    await click(details(some))
    await click(details(none))
    expect(some.querySelector('[data-testid="v85-claim-counts"]')?.textContent).toBe('引文對得上、還沒檢查意思 2反例 1')
    expect(some.querySelector('[data-testid="v85-claim-support"]')).toBeNull()
    expect(some.querySelector('[data-testid="v85-claim-mismatch"]')).toBeNull()
    expect(none.querySelector('[data-testid="v85-claim-counts"]')).toBeNull()
    expect(none.textContent).not.toMatch(/ 0/)
  })

  it('the menu works by keyboard: arrows move, Escape closes and returns focus', async () => {
    stub([], { claims: [claim({})] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(details(el))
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
    await click(details(el))
    await tick()
    expect([...el.querySelectorAll('[data-testid="v85-claim-version"]')].map((p) => p.textContent)).toEqual([
      '第 1 版 · Sai 提出 · 11/7：成本降低 30%', '第 2 版 · 你更正 · 11/8：成本降低 25%'])
    expect(el.querySelector('[data-testid="v85-claim-evidence"]')?.textContent).toContain('寫給舊的寫法，不再計數')
  })

  it('names the duplicate and a bad transition in plain words', async () => {
    stub([], { claims: [claim({ status: 'archived' })], act: () => json({ ok: false, error: 'bad_transition' }, 409) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect([...el.querySelectorAll('[data-action]')].map((b) => b.textContent)).toEqual(['詳細資料'])
    expect(await openMenu(el)).toEqual(['恢復'])
    await click(document.querySelector('[role="menuitem"][data-action="restore"]'))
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
    expect(box?.textContent).toContain('1 項內容')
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
    expect(el.querySelector('[data-testid="v85-support-result"]')?.textContent).toContain('問了 1 項：支持 1。')
  })
})

it('says how many items are asked again, only when there are some', async () => {
  for (const [asked_again, shown] of [[2, '其中 2 項以前已標成「支持」，這次會重問'], [0, null]] as const) {
    stub([], { claims: [claim({})], preview: preview({ evidence: 5, asked_again }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-support-ask"]'))
    const line = el.querySelector('[data-testid="v85-support-again"]')
    if (shown) expect(line?.textContent).toContain(shown)
    else expect(line).toBeNull()
  }
})

it('names a local engine by its name in the check consent', async () => {
  stub([], { claims: [claim({})], preview: preview({ provider: 'local_openai_compatible', models: ['qwen2.5:7b'], local: true }) })
  const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
  await click(el.querySelector('[data-testid="v85-support-ask"]'))
  const box = el.querySelector('[data-testid="v85-support-consent"]')
  expect(box?.querySelector('small')?.textContent).toContain(' · 要交給本機的模型')
  expect(box?.querySelector('p')?.textContent).toContain('qwen2.5:7b（本機）')
  expect(box?.querySelector('label')?.textContent).toContain('我同意把上面寫的內容送給 qwen2.5:7b（本機）')
})

it.each([false, undefined])('the check consent says the text leaves this computer when the runtime says local %s', async (local) => {
  stub([], { claims: [claim({})], preview: preview({ provider: 'local_openai_compatible', models: ['qwen2.5:7b'], local }) })
  const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
  await click(el.querySelector('[data-testid="v85-support-ask"]'))
  const box = el.querySelector('[data-testid="v85-support-consent"]')
  expect(box?.querySelector('small')?.textContent).toContain(' · 要送出這台電腦')
  expect(box?.textContent).not.toContain('本機')
})

it('a check whose service moved asks again on the new description, without the old tick', async () => {
  const opts: StubOpts = { claims: [claim({})], refused: 'consent_mismatch', preview: preview({ egress_host: '127.0.0.1', local: true }) }
  const calls: Call[] = []
  stub(calls, opts)
  const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
  await click(el.querySelector('[data-testid="v85-support-ask"]'))
  await click(el.querySelector('[data-testid="v85-support-agree"]'))
  opts.preview = preview({ egress_host: '192.168.1.20', local: false })
  await click(el.querySelector('[data-testid="v85-support-go"]'))
  const box = el.querySelector('[data-testid="v85-support-consent"]')
  expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ consent: { egress_host: '127.0.0.1' } })
  expect(box?.querySelector('small')?.textContent).toContain('要送出這台電腦')
  expect(box?.querySelector<HTMLInputElement>('input[type="checkbox"]')?.checked).toBe(false)
})

it.each([
  ['zh-TW', '另一個程式正在使用檔案庫的檔案'],
  ['en', 'Another program is using a file of the Archive'],
] as const)('says why nothing can be checked while another program holds the import record (%s)', async (locale, why) => {
  await setAppLocale(locale)
  try {
    const opts: StubOpts = { claims: [claim({})], held: true }
    stub([], opts)
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const alerts = () => [...el.querySelectorAll('[data-testid="v85-claims"] [role="alert"]')].map((a) => a.textContent)
    expect(alerts()).toEqual([expect.stringContaining(why)])
    opts.held = false
    await click(el.querySelector('[data-testid="v85-support-ask"]'))
    expect(alerts()).toEqual([])
    await click(el.querySelector('[data-testid="v85-support-agree"]'))
    opts.held = true
    await click(el.querySelector('[data-testid="v85-support-go"]'))
    expect(alerts()).toEqual([expect.stringContaining(why)])
  } finally {
    await setAppLocale('zh-TW')
  }
})

it('says how many claims an import record Sai cannot read hides, and lists them when it can be read again', async () => {
  const opts: StubOpts = { hidden: 2 }
  const calls: Call[] = []
  stub(calls, opts)
  const el = await draw(<TopicClaims regionId="dom_1" title={title} stamp="|col_1.json" />)
  const alert = () => el.querySelector('[data-testid="v85-claims"] [role="alert"]')?.textContent
  expect(alert()).toContain('這一區有 2 條主張現在沒有列出，也不能檢查')
  expect(el.textContent).not.toContain('這裡還沒有主張')
  Object.assign(opts, { hidden: 0, claims: [claim({})] })
  const said: string[] = []
  const watch = new MutationObserver(() => said.push(el.textContent ?? ''))
  watch.observe(el, { childList: true, subtree: true, characterData: true })
  await act(async () => { root?.render(<TopicClaims regionId="dom_1" title={title} stamp="|" />) })
  await tick()
  watch.disconnect()
  expect(alert()).toBeUndefined()
  expect(el.querySelector('[data-claim-id="clm_1"]')).not.toBeNull()
  expect(said.length).toBeGreaterThan(0)
  expect(said.join()).not.toContain('這裡還沒有主張')
})

it('says nothing about hidden claims in a region that lost none', async () => {
  stub([])
  const el = await draw(<TopicClaims regionId="dom_1" title={title} stamp="|col_1.json" />)
  expect(el.querySelector('[data-testid="v85-claims"] [role="alert"]')).toBeNull()
  expect(el.textContent).toContain('這裡還沒有主張')
})

it.each([
  ['zh-TW', '有 2 條主張不會送去檢查。', '都檢查過了'],
  ['en', '2 claims are not sent to be checked.', 'All checked'],
] as const)('says how many claims a source taken away keeps from the check, and why (%s)', async (locale, why, done) => {
  await setAppLocale(locale)
  try {
    for (const left of [true, false]) {
      stub([], { claims: [claim({})], preview: preview({ held_back: 2, ...(left ? {} : { ok: false, error: 'nothing_to_check', evidence: 0 }) }) })
      const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
      expect(el.querySelector('[data-testid="v85-support-held"]')?.textContent).toContain(why)
      expect(el.querySelector('[data-testid="v85-support-ask"]')?.textContent).not.toBe(done)
      act(() => root?.unmount())
    }
  } finally {
    await setAppLocale('zh-TW')
  }
})

describe('contradictions', () => {
  const counter = ev({ id: 'e2', side: 'counter', counted: 'counter', support_label: 'CONTRADICTED', set_by: 'model', model_label: 'CONTRADICTED',
    ref: { source_id: 'b', segment_id: null, quote: '成本增加 10%', independence_key: 'b', source_rev: null, context: null, origin: 'contradiction' } })
  const question = { said: 'e1', against: 'e2', at: '2026-11-08T00:00:00Z' }

  it('asks only what the runtime marked as a question, with what each book says in plain words', async () => {
    stub([], { claims: [
      claim({ counter: [counter], counter_count: 1 }),
      claim({ id: 'clm_2', text: '成本會降', counter: [counter], counter_count: 1, question }),
    ] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const rows = el.querySelectorAll('[data-testid="v85-contradiction"]')
    expect(rows).toHaveLength(1)
    expect([...rows[0].querySelectorAll('[data-testid="v85-contradiction-side"]')].map((q) => q.textContent)).toEqual([
      'SPEC.yaml說：「成本降低 30%」', '去年的報告.md說：「成本增加 10%」'])
    expect(rows[0].textContent).toContain('「成本會降」。這句對嗎？')
    expect([...rows[0].querySelectorAll('.opts button')].map((b) => b.textContent)).toEqual(['對', '不對'])
    expect(rows[0].textContent).not.toMatch(/本機比對|來源版本|反例/)
  })

  it('without a question it says when Sai will ask', async () => {
    stub([], { claims: [claim({ counter: [counter], counter_count: 1 })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-contradiction"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-contradictions"]')?.textContent).toContain('沒有要問你的。')
  })

  it('shows one pair at a time and can go on without an answer', async () => {
    const calls: Call[] = []
    stub(calls, { claims: ['甲', '乙'].map((text, i) => claim({ id: `clm_${i}`, text, counter: [counter], counter_count: 1, question })) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const shown = () => [...el.querySelectorAll('[data-testid="v85-contradiction"]')].map((r) => r.getAttribute('data-claim-id'))
    expect(shown()).toEqual(['clm_0'])
    expect(el.textContent).toContain('第 1／2 組')
    await click(el.querySelector('[data-testid="v85-contradiction-next"]'))
    expect(shown()).toEqual(['clm_1'])
    await click(el.querySelector('[data-testid="v85-contradiction-next"]'))
    expect(shown()).toEqual(['clm_0'])
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('with no claim there is no contradiction block at all', async () => {
    stub([], { claims: [] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-contradictions"]')).toBeNull()
    expect(el.querySelector('[data-testid="v85-contra-ask"]')).toBeNull()
  })

  it('the answer goes to the listed claim that the wording belongs to, and the claims are read again', async () => {
    const calls: Call[] = []
    const claims = [claim({ version: 3, text: '甲' }), claim({ id: 'clm_2', text: '甲二', fold_into: 'clm_1', counter: [counter], counter_count: 1, question })]
    stub(calls, { claims, act: () => { claims.pop(); return json({ claim: claim({ status: 'confirmed', version: 4 }) }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const row = el.querySelector('[data-testid="v85-contradiction"]')
    expect(row?.textContent).toContain('「甲」。這句對嗎？')
    await click(row?.querySelector('[data-action="confirm"]'))
    await tick()
    expect(document.activeElement?.textContent).toBe('兩份來源說法相反')
    const sent = calls.find((c) => c.method === 'POST')
    expect(sent?.url).toContain('/v1/claims/clm_1/confirm')
    expect(sent?.body).toEqual({ version: 3 })
    expect(el.querySelector('[data-testid="v85-contradiction"]')).toBeNull()
  })

  it('leaves a space between the source and what it says in English', async () => {
    await setAppLocale('en')
    try {
      stub([], { claims: [claim({ counter: [counter], counter_count: 1, question })] })
      const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
      const sides = [...el.querySelectorAll('[data-testid="v85-contradiction-side"]')].map((s) => s.textContent)
      expect(sides).toHaveLength(2)
      for (const said of sides) expect(said).toMatch(/\S says: "/)
    } finally {
      await setAppLocale('zh-TW')
    }
  })

  it('對 goes to the wording in question when the listed claim is already confirmed, since confirming that again writes nothing', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({ status: 'confirmed', text: '甲' }), claim({ id: 'clm_2', text: '甲二', fold_into: 'clm_1', counter: [counter], counter_count: 1, question })] })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    await click(el.querySelector('[data-testid="v85-contradiction"] [data-action="confirm"]'))
    expect(calls.find((c) => c.method === 'POST')?.url).toContain('/v1/claims/clm_2/confirm')
  })

  it('a model is asked about contradictions only after the Owner agrees to the preview', async () => {
    const calls: Call[] = []
    stub(calls, { claims: [claim({})], preview: preview({ evidence: 2 }) })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(calls.filter((c) => c.url.includes('contradiction-check')).map((c) => c.method)).toEqual(['GET'])
    await click(el.querySelector('[data-testid="v85-contra-ask"]'))
    expect(calls.filter((c) => c.url.includes('contradiction-check')).map((c) => c.method)).toEqual(['GET', 'GET'])
    expect(el.querySelector('[data-testid="v85-contra-consent"]')?.textContent).toContain('2 組「主張、另一份來源的引文、引文前後的原文和上方的標題」')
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
    expect(el.querySelector('[data-testid="v85-support-ask"]')?.textContent).toBe('請模型檢查主張（3 項）')
    expect(el.querySelector('[data-testid="v85-support-explain"]')?.textContent).toBe('問模型：引文有沒有說到主張，相近的兩句是不是同一個意思。同一個意思的會合併成一條。')
    expect(el.querySelector('[data-testid="v85-contra-ask"]')?.textContent).toBe('找可能的矛盾（3 組）')
    expect(el.querySelector('[data-testid="v85-contra-explain"]')?.textContent).toBe('問模型：另一份來源有沒有說相反的話。主張自己的引文也檢查過，才會拿來問你。')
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
      `上次檢查：11/14 ${String(at.getHours()).padStart(2, '0')}:05。問了 3 項：支持 1、資訊不足 1、模型沒有回答 1。`)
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
    expect(el.querySelector('[data-testid="v85-support-result"]')?.textContent).toContain('問了 1 項：支持 1。')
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

  it('a check whose model named too many pairs says that Sai did not use the answer, and what is left', async () => {
    stub([], { claims: [claim({})], last: { support: record({ error: 'named_too_many', not_checked: 3 }) } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    expect(el.querySelector('[data-testid="v85-support-result"] [role="alert"]')?.textContent).toContain('Sai 沒有採用')
    expect(el.querySelector('[data-testid="v85-support-not-checked"]')?.textContent).toContain('還有 3 項')
  })

  it.each([
    ['zh-TW', 'host_changed', '位址在檢查途中變了'], ['en', 'host_changed', 'The address of the model service changed during the check'],
    ['zh-TW', 'collection_busy', '檢查途中，另一個程式正在使用檔案庫的檔案'], ['en', 'collection_busy', 'Another program was using a file of the Archive during the check'],
  ] as const)('a check in %s that stopped with %s says why, and keeps its results', async (language, error, said) => {
    await setAppLocale(language)
    try {
      stub([], { claims: [claim({})], last: { support: record({ error, not_checked: 3 }) } })
      const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
      const shown = el.querySelector('[data-testid="v85-support-result"]')!
      expect(shown.querySelector('[role="alert"]')?.textContent).toContain(said)
      expect(shown.querySelectorAll('[data-testid="v85-support-row"]')).toHaveLength(1)
    } finally {
      await setAppLocale('zh-TW')
    }
  })

  it.each(['EMPTY_ANSWER', 'not_json'])('a check with a %s answer says how many were not checked, and never that it found nothing', async (error) => {
    const missed = { claim_id: 'clm_1', text: '成本降低 30%', quote: 'q', model_label: null, outcome: 'no_answer' } as const
    const none = record({ kind: 'contradictions', error, labelled: 0, not_checked: 1, results: [missed] })
    const some = record({ error, asked: 2, labelled: 1, not_checked: 1, results: [...record().results, missed] })
    stub([], { claims: [claim({})], last: { support: some, contradiction: none } })
    const el = await draw(<TopicClaims regionId="dom_1" title={title} />)
    const [support, contra] = ['support', 'contra'].map((k) => el.querySelector(`[data-testid="v85-${k}-result"]`)!)
    expect(support.querySelector('[data-testid="v85-support-not-checked"]')?.textContent).toBe('還有 1 項沒有檢查。可以再按一次。')
    expect(support.querySelector('[role="alert"]')).toBeNull()
    expect(contra.querySelector('[role="alert"]')?.textContent).toBe('模型沒有回答，標籤維持原樣。可以稍後再試。')
    expect(contra.querySelector('[data-testid="v85-contra-not-checked"]')?.textContent).toBe('還有 1 組沒有檢查。可以再按一次。')
    expect(contra.textContent).not.toContain('沒有找到矛盾')
    expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-support-ask"]')?.disabled).toBe(false)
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
    await click(details(el))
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
