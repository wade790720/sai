/**
 * @vitest-environment happy-dom
 *
 * DOMAIN-REPORT-P0-001 PR2: nothing is sent before the Owner agrees under the preview; the grant
 * repeats what the preview showed; progress, versions and citation expansion read the runtime as is.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '../../../i18n'
import { DomainReportPanel } from './DomainReport'
import { citeDetail, citeIdOf, currentPhase, latestJob } from './domainReportModel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const DOM = 'dom_1'
const preview = {
  purpose: 'domain_report', domain_id: DOM, domain: '行銷', question: 'Q?', question_auto: false,
  providers: [{ provider: 'qwen', models: ['qwen-max'], egress_host: 'q.example' }, { provider: 'cerebras', models: ['gpt-oss-120b'], egress_host: 'c.example' }],
  scope: 'scope1', search: { provider: 'tavily', egress_host: 'api.tavily.com', max_searches: 25, window: 'year', available: true },
  budget: { max_calls: 30, max_tokens: 900000, max_cost_usd: 2, deadline_minutes: 15 }, sends: '只送出領域名稱與問題', blocked: [] as string[],
}
const report = {
  id: 'drep_1', domain_id: DOM, version: 2, job_id: 'ljob_1', question: 'Q?', created_at: '2026-11-03T00:00:00Z', mock: false,
  markdown: '## 一句話答案\n可以 [S1](https://a.example/x)。',
  sources: [{ cite_id: 'S1', title: 'Source A', url: 'https://a.example/x', publisher: 'A', published_at: '2026-01-02' }],
  claims: [{ claim_id: 'C1', text: '主張一', verdict_zh: '有證據支持', cite_ids: ['S1'], supporting: [{ cite_id: 'S1', quote: 'quoted words' }], challenging: [] }],
}

type Call = { method: string; url: string; body: Record<string, unknown> | null }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

function stub(calls: Call[], opts: { jobs?: unknown[]; reports?: unknown[]; blocked?: string[] } = {}) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.includes('/v1/domain-reports/preview')) return json({ preview: { ...preview, blocked: opts.blocked ?? [] } })
    if (url.includes('/v1/domain-reports?')) return json({ reports: opts.reports ?? [] })
    if (url.includes('/v1/domain-reports/drep_1')) return json({ report })
    if (url.endsWith('/v1/library/grants')) return json({ grant: { id: 'grant_1' } }, 201)
    if (url.endsWith('/v1/library/jobs') && method === 'POST') {
      return json({ job: { id: 'ljob_new', state: 'PENDING', kind: 'domain_report', inputs: { domain_id: DOM }, phases: {}, reason: null } }, 201)
    }
    if (url.endsWith('/v1/library/jobs')) return json({ jobs: opts.jobs ?? [] })
    return json({})
  }))
}

let root: Root | null = null
const mount = async () => {
  const el = document.createElement('div')
  document.body.appendChild(el)
  root = createRoot(el)
  await act(async () => { root!.render(<DomainReportPanel domainId={DOM} t={i18n.getFixedT('zh-TW', 'saiKnowledge')} />) })
}
afterEach(() => {
  act(() => { root?.unmount() })
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})
const q = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)
const sent = (calls: Call[]) => calls.filter((c) => c.method === 'POST' && !c.url.includes('/preview'))

describe('DomainReportPanel', () => {
  it('shows the preview first and starts only on agree, with the consent the preview showed', async () => {
    const calls: Call[] = []
    stub(calls)
    await mount()
    await vi.waitFor(() => expect(q('dr-start')).toBeTruthy())
    await act(async () => { q('dr-start')!.click() })
    await act(async () => { q('dr-ask')!.querySelector<HTMLButtonElement>('button[type="submit"]')!.click() })
    await vi.waitFor(() => expect(q('dr-consent')).toBeTruthy())
    const text = q('dr-consent')!.textContent ?? ''
    expect(text).toContain('qwen / qwen-max')
    expect(text).toContain('cerebras / gpt-oss-120b')
    expect(text).toContain('25')
    expect(sent(calls)).toEqual([])  // nothing sent before agree

    await act(async () => { q('dr-agree')!.click() })
    await vi.waitFor(() => expect(q('dr-progress')).toBeTruthy())
    const grant = calls.find((c) => c.url.endsWith('/v1/library/grants'))!
    expect(grant.body).toMatchObject({ consent: { purpose: 'domain_report', domain_id: DOM, scope: 'scope1', search: { max_searches: 25 } } })
    expect(grant.body).not.toHaveProperty('max_cost_usd')  // no price stated: no cost cap is claimed
    expect(calls.find((c) => c.url.endsWith('/v1/library/jobs') && c.method === 'POST')!.body).toEqual({ grant_id: 'grant_1' })
  })

  it('a blocked preview names the reason and offers no agree button', async () => {
    stub([], { blocked: ['SEARCH_UNAVAILABLE'] })
    await mount()
    await vi.waitFor(() => expect(q('dr-start')).toBeTruthy())
    await act(async () => { q('dr-start')!.click() })
    await act(async () => { q('dr-ask')!.querySelector<HTMLButtonElement>('button[type="submit"]')!.click() })
    await vi.waitFor(() => expect(q('dr-blocked')).toBeTruthy())
    expect(q('dr-blocked')!.textContent).toContain('網路搜尋')
    expect(q('dr-agree')).toBeNull()
  })

  it('a running job shows its phase and no start button', async () => {
    stub([], { jobs: [{ id: 'ljob_1', state: 'RUNNING', kind: 'domain_report', inputs: { domain_id: DOM }, phases: { phase1: { status: 'COMPLETE' } }, reason: null, created_at: '2026-11-03' }] })
    await mount()
    await vi.waitFor(() => expect(q('dr-progress')).toBeTruthy())
    expect(q('dr-progress')!.querySelector('li.now')!.textContent).toBe('網路查證')
    expect(q('dr-start')).toBeNull()
  })

  it('opens a version and expands a citation to its source and quote', async () => {
    stub([], { reports: [{ ...report, markdown: undefined }] })
    await mount()
    await vi.waitFor(() => expect(document.querySelector('.dr-versions button')).toBeTruthy())
    await act(async () => { document.querySelector<HTMLButtonElement>('.dr-versions button')!.click() })
    await vi.waitFor(() => expect(document.querySelector('.dr-cite')).toBeTruthy())
    await act(async () => { document.querySelector<HTMLButtonElement>('.dr-cite')!.click() })
    const detail = q('dr-detail')!.textContent ?? ''
    expect(detail).toContain('Source A')
    expect(detail).toContain('quoted words')
    expect(detail).toContain('主張一')
  })
})

describe('domainReport model', () => {
  it('picks the newest report job of this Domain only', () => {
    const jobs = [
      { id: 'a', kind: 'domain_report', inputs: { domain_id: DOM }, created_at: '2026-11-01' },
      { id: 'b', kind: 'domain_report', inputs: { domain_id: DOM }, created_at: '2026-11-02' },
      { id: 'c', kind: 'domain_report', inputs: { domain_id: 'other' }, created_at: '2026-11-03' },
      { id: 'd', kind: 'organize', created_at: '2026-11-04' },
    ]
    expect(latestJob(jobs as never, DOM)?.id).toBe('b')
  })

  it('reads the current phase, cite marks and cite details', () => {
    expect(currentPhase({ phases: { phase1: { status: 'COMPLETE' }, phase2: { status: 'COMPLETE_WITH_LIMITATIONS' } } } as never)).toBe('phase3')
    expect(citeIdOf('S12')).toBe('S12')
    expect(citeIdOf('see here')).toBeNull()
    expect(citeDetail(report, 'S1')?.quotes).toEqual([{ claim: '主張一', quote: 'quoted words', stance: 'supports' }])
    expect(citeDetail(report, 'S9')).toBeNull()
  })
})
