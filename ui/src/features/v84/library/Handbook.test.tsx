/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { HandbookDocument, HandbookJob, HandbookOverview, HandbookPassage } from '../../../lib/runtimeApi'
import { Handbook } from './Handbook'
import { blocksOf } from './handbookBlocks'
import { leavePage, returnFrom } from './kept'
import type { LibraryContext } from './LibraryScreens'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body }) as unknown as Response

const cite = (over = {}) => ({
  by: 'source' as const, source_id: 'web:x/y', segment_id: 'segment.0002', page: 3, quote: '押金收兩個月。',
  context: '簽約前先談好。押金收兩個月。退租時退還。', lead_in: '租約要點\n押金', ...over,
})
let n = 0
const row = (kind: HandbookPassage['kind'], text: string, over: Partial<HandbookPassage> = {}): HandbookPassage =>
  ({ id: `p${++n}`, block: n, kind, text, marks: ['sai'], citations: [], ...over })
const PASSAGES = () => [
  row('heading', '# 開店指南', { id: 'title' }),
  row('text', '押金通常是兩個月。', { id: 'quoted', marks: ['quotes_source'], citations: [cite()] }),
  row('text', '我們談到一個月。', { id: 'mine', marks: ['quotes_person'], citations: [{ by: 'person', question_id: 'q1', quote: '我們談到一個月。' }] }),
  row('text', '先想清楚再簽。', { id: 'own' }),
  row('text', '押金兩個月，別急著付。', { id: 'mixed', marks: ['quotes_source', 'sai'], citations: [cite({ lead_in: null })] }),
  row('text', '這一段沒核對。', { id: 'open', marks: ['unchecked'] }),
  row('text', '', { id: 'gone1', marks: ['removed'] }),
  row('text', '', { id: 'gone2', marks: ['removed'] }),
  row('list', '- 看水電', { id: 'l1', block: 900, marks: ['quotes_source'], citations: [cite()] }),
  row('list', '  - 看電表', { id: 'l2', block: 900 }),
  row('table_head', '| 項目 | 金額 |\n| --- | --- |', { id: 'th', block: 901 }),
  row('table', '| 押金 | 兩個月 |', { id: 't1', block: 901, marks: ['quotes_source'], citations: [cite()] }),
]
const book = (over: Partial<HandbookDocument> = {}): HandbookDocument => ({
  id: 'hb_1', version: 2, status: 'COMPLETE', at: '2026-12-20T08:00:00Z', reasons: [], stale_reason: null, provider: 'qwen', models: ['qwen-a'],
  passages: PASSAGES(),
  sources: [
    { id: 'web:x/y', title: '租約筆記', chars_total: 900, chars_read: 900, shown: 'whole', cited: 4, available: true },
    { id: 'b', title: '裝修筆記', chars_total: 5000, chars_read: 1200, shown: 'opening', cited: 0, available: true },
  ],
  not_used: [{ id: 'b', title: '裝修筆記', reason: 'no_passage', detail: null }],
  questions: [{ id: 'q1', text: '第一家店的押金談到多少？' }, { id: 'q2', text: '哪一天開幕？' }],
  answers: [{ question_id: 'q1', question: '第一家店的押金談到多少？', text: '我們談到一個月。' }],
  replies: [{ question_id: 'q1', question: '第一家店的押金談到多少？', text: '我們談到一個月。', in_handbook: true }],
  quote_check: { total: 6, verbatim: 5 }, ...over,
})
const job = (over: Partial<HandbookJob> = {}): HandbookJob =>
  ({ id: 'hbj_1', state: 'RUNNING', step: 'write', done: 0, total: null, error: null, status: null, resumable: false, uncertain: false, lost: [], provider: 'qwen', scope: 'sha', ...over })
const PREVIEW = {
  ok: true, count: 2, min: 2, max: 10, purpose: 'handbook', provider: 'qwen', model: 'qwen-a', chain: ['qwen-a', 'qwen-b'], scope: 'sha', calls: 12, answers: 0, egress_host: 'models.example.com', local: false,
  sources: [{ id: 'web:x/y', title: '租約筆記', chars_total: 900, chars_read: 900, shown: 'whole' as const }, { id: 'b', title: '裝修筆記', chars_total: 5000, chars_read: 1200, shown: 'opening' as const }],
}
const CONSENT = { purpose: 'handbook', provider: 'qwen', egress_host: 'models.example.com', chain: ['qwen-a', 'qwen-b'], scope: 'sha', calls: 12 }

let over: Partial<HandbookOverview> | null = {}
let standing: HandbookOverview['standing'] = null
let start: () => Response | Promise<Response> = () => json({ job: job() }, 202)
let poll: HandbookJob | null = job()
let answered: () => Response | Promise<Response> = () => json({ handbook: book() })
let jobReads = 0
let sent: { url: string; body: Record<string, unknown> }[] = []
let root: Root | null = null
let host: HTMLElement | null = null
const made = vi.fn()
const leave = () => { act(() => root?.unmount()); host?.remove(); root = null }

beforeEach(() => {
  over = {}; standing = null; start = () => json({ job: job() }, 202); poll = job(); answered = () => json({ handbook: book() }); jobReads = 0; sent = []; made.mockClear(); history.replaceState(null, '')
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    if (init?.method === 'POST') sent.push({ url, body: JSON.parse(String(init.body)) as Record<string, unknown> })
    if (url.endsWith('/answers')) return answered()
    if (url.includes('/v1/library/handbook/jobs/')) { jobReads += 1; return poll ? json({ job: poll }) : json({ error: 'x' }, 500) }
    if (init?.method === 'POST') return start()
    if (url.includes('/v1/library/handbook')) return over ? json({ preview: PREVIEW, standing, handbook: null, newer_partial: null, job: null, ...over }) : json({ error: 'x' }, 500)
    return json(standing)
  }))
})
afterEach(() => { vi.useRealTimers(); leave(); vi.unstubAllGlobals(); vi.restoreAllMocks(); history.replaceState(null, '') })

const ctx = { lib: { sources: [], tree: null } } as unknown as LibraryContext
/** The Library changed, so the page reads the handbook again. */
const libraryChanged = async () => {
  act(() => root?.render(<Handbook regionId="dom_a" ctx={{ lib: { sources: [], tree: null } } as unknown as LibraryContext} onMade={made} />))
  await settle()
}
const type = (id: string, value: string) => act(() => {
  const box = host!.querySelector<HTMLTextAreaElement>(`[data-question-id="${id}"] textarea`)!
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, value)
  box.dispatchEvent(new Event('input', { bubbles: true }))
})
const typed = (id: string) => host!.querySelector<HTMLTextAreaElement>(`[data-question-id="${id}"] textarea`)!.value
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); await new Promise((r) => setTimeout(r, 0)) })
async function show() {
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  act(() => root?.render(<Handbook regionId="dom_a" ctx={ctx} onMade={made} />))
  await settle()
}
const at = (id: string) => host!.querySelector<HTMLElement>(`[data-testid="v85-handbook${id}"]`)
const text = (id = '') => at(id)?.textContent ?? ''
const press = async (el: Element | null | undefined) => { expect(el).toBeTruthy(); act(() => (el as HTMLElement).click()); await settle() }
const why = (id: string) => host!.querySelector(`[data-testid="v85-handbook-why"][data-passage-id="${id}"]`)
const open = async (id: string) => { await press(why(id)); return at('-panel')! }
const read = async (value: Partial<HandbookOverview> = {}) => { over = { handbook: book(), ...value }; await show(); await press(at('-read')) }

describe('asking for a handbook', () => {
  it('shows what goes where before anything is sent, and sends exactly the shown consent', async () => {
    await show()
    expect(text()).toContain('做跨書整理長版')
    await press(at('-make'))
    expect(sent).toEqual([])
    const plan = text('-plan')
    for (const part of ['最多 12 次呼叫', '租約筆記 · 全文 900 字', '裝修筆記 · 讀 1200 / 5000 字', '會標成不完整']) expect(plan).toContain(part)
    expect(at('-send')).toHaveProperty('disabled', true)
    await press(at('-agree'))
    await press(at('-send'))
    expect(sent.map((s) => s.body)).toEqual([{
      region_id: 'dom_a', language: 'zh-TW', consent: CONSENT,
    }])
    expect(text('-running')).toContain('正在寫正文')
  })

  it.each([
    ['too_few_sources', { count: 1 }, '做長版至少要 2 份來源。這個區域能用的有 1 份。'],
    ['too_many_sources', { count: 14 }, '一份長版最多用 10 份來源。這個區域有 14 份'],
    ['no_model', {}, '沒有可用的模型服務'],
  ])('says why it cannot start: %s', async (error, extra, line) => {
    over = { preview: { ...PREVIEW, ok: false, error, ...extra } }
    await show()
    expect(text('-blocked')).toContain(line)
    expect(at('-make')).toBeNull()
  })

  it('under the standing grant asks for no second consent, and asks after all when the grant went off', async () => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    start = () => json({ error: 'standing_off' }, 409)
    await show()
    await press(at('-make'))
    expect(at('-agree')).toBeNull()
    standing = null
    await press(at('-send'))
    expect(sent[0].body).toMatchObject({ standing: true })
    expect(at('-agree')).not.toBeNull()
    expect(at('-send')).toHaveProperty('disabled', true)
  })

  it.each([
    ['the plan changed', () => json({ error: 'consent_mismatch' }, 409), '所以沒有開始'],
    ['the page is older than Sai', () => json({ error: 'consent_required' }, 400), '請重新整理頁面'],
    ['no answer came', () => Promise.reject(new TypeError('offline')), '不確定有沒有開始'],
  ])('says what is known when %s', async (_case, answer, line) => {
    start = answer
    await show()
    await press(at('-make')); await press(at('-agree')); await press(at('-send'))
    expect(text('-error')).toContain(line)
  })

  it('says a handbook could not be read, with a way to try again', async () => {
    over = null
    await show()
    expect(text()).toContain('讀不到長版')
    over = {}
    await press([...host!.querySelectorAll('button')].find((b) => b.textContent === '再試一次') ?? host!.querySelector('[role="alert"] button, [role="alert"] a'))
    expect(at('-make')).not.toBeNull()
  })
})

describe('a plan that changes under the consent', () => {
  const GROWN = { ...PREVIEW, scope: 'sha-new', calls: 13, sources: [...PREVIEW.sources, { id: 'c', title: '後來的來源', chars_total: 50, chars_read: 50, shown: 'whole' as const }] }
  const ticked = () => at('-agree')!.getAttribute('aria-checked') === 'true' || (at('-agree') as HTMLInputElement).checked === true
  const asksAgain = () => {
    expect(text('-plan')).toContain('後來的來源')
    expect(ticked()).toBe(false)
    expect(at('-send')).toHaveProperty('disabled', true)
  }

  it('takes the tick away when a source arrives, and says that the plan changed', async () => {
    await show()
    await press(at('-make')); await press(at('-agree'))
    expect(ticked()).toBe(true)
    await libraryChanged()
    expect(ticked(), 'the same plan keeps it').toBe(true)
    over = { preview: GROWN }
    await libraryChanged()
    asksAgain()
    expect(text('-plan-changed')).toContain('和剛才顯示的不同')
    over = {}
    await libraryChanged()
    expect(ticked(), 'the first plan again needs its own tick').toBe(false)
    expect(sent).toEqual([])
  })

  it('takes the tick away when an answer is saved', async () => {
    await read()
    await press(at('-make')); await press(at('-agree'))
    await press(tab('只有你知道的事'))
    type('q2', '十月一日')
    over = { handbook: book(), preview: { ...PREVIEW, scope: 'sha-answer', answers: 2 } }
    await press(at('-save'))
    expect(text('-plan')).toContain('你補充的 2 則回答')
    expect(ticked()).toBe(false)
    expect(at('-send')).toHaveProperty('disabled', true)
  })

  it('sends the plan as it was shown, and after a refusal shows the new one and asks again', async () => {
    await show()
    await press(at('-make')); await press(at('-agree'))
    over = { preview: GROWN }
    start = () => json({ error: 'consent_mismatch', reason: 'scope_changed' }, 409)
    await press(at('-send'))
    expect(sent.map((s) => s.body.consent)).toEqual([expect.objectContaining({ scope: 'sha', calls: 12 })])
    expect(text('-error')).toContain('所以沒有開始')
    asksAgain()
    start = () => json({ job: job() }, 202)
    await press(at('-agree')); await press(at('-send'))
    expect(sent[1].body.consent).toMatchObject({ scope: 'sha-new', calls: 13 })
    expect(at('-running')).not.toBeNull()
  })

  it('under the standing grant sends the shown plan along, and shows the new one when the runtime refuses it', async () => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    await show()
    await press(at('-make'))
    over = { preview: GROWN }
    start = () => json({ error: 'consent_mismatch', reason: 'scope_changed' }, 409)
    const reads = vi.mocked(fetch).mock.calls.length
    await press(at('-send'))
    expect(String(vi.mocked(fetch).mock.calls[reads][0]), 'nothing is read before the request').toBe(sent[0].url)
    expect(sent.map((s) => s.body)).toEqual([{ region_id: 'dom_a', language: 'zh-TW', standing: true, consent: CONSENT }])
    expect(text('-plan')).toContain('後來的來源')
    expect(text('-error')).toContain('和剛才顯示的不同')
    start = () => json({ job: job() }, 202)
    await press(at('-send'))
    expect(sent[1].body).toMatchObject({ standing: true, consent: { scope: 'sha-new', calls: 13 } })
  })

  it.each([
    ['local_openai_compatible', true, '要交給本機的模型', '要送出這台電腦'], ['local_openai_compatible', false, '要送出這台電腦', '本機'],
    ['qwen', false, '要送出這台電腦', '本機'], ['qwen', true, '要交給本機的模型', '要送出這台電腦'],
  ])('says where the text goes for %s, local %s, as the runtime says and not by its name', async (provider, local, line, not) => {
    over = { preview: { ...PREVIEW, provider, local } }
    await show()
    await press(at('-make'))
    expect(text('-plan')).toContain(line)
    expect(text('-plan')).not.toContain(not)
  })
})

describe('a run', () => {
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  const watch = async () => {
    vi.useFakeTimers()
    host = document.body.appendChild(document.createElement('div'))
    root = createRoot(host)
    act(() => root?.render(<Handbook regionId="dom_a" ctx={ctx} onMade={made} />))
    await wait(10)
  }

  it('stays on the page while its state cannot be read, and is asked for less and less often', async () => {
    over = { job: job({ step: 'match', done: 2, total: 5 }) }
    await watch()
    poll = null; over = null
    await wait(3100)
    expect(at('-running')).not.toBeNull()
    expect(text('-run-unread')).toContain('讀不到最新的進度')
    expect(at('-make')).toBeNull()
    for (let second = 0; second < 60; second += 1) await wait(1000)
    expect(jobReads).toBeGreaterThan(3)
    expect(jobReads).toBeLessThan(7)
    expect(at('-running')).not.toBeNull()
    expect(at('-make')).toBeNull()
    poll = job({ step: 'review', done: 4, total: 5 })
    await wait(48_000)
    expect(at('-run-unread')).toBeNull()
    poll = job({ state: 'DONE', status: 'COMPLETE' }); over = { handbook: book(), job: poll }
    await wait(3100)
    expect(at('-running')).toBeNull()
    expect(at('-read')).not.toBeNull()
  })

  it('that ended while the page cannot be read offers no new run until it can', async () => {
    over = { job: job() }
    await watch()
    poll = job({ state: 'DONE', status: 'COMPLETE' }); over = null
    await wait(3100)
    expect(text('-unread')).toContain('沒有更新成功')
    expect(at('-make')).toBeNull()
    over = { handbook: book(), job: poll }
    act(() => at('-unread')!.querySelector<HTMLElement>('button, a')!.click())
    await wait(10)
    expect(at('-unread')).toBeNull()
    expect(at('-make')).not.toBeNull()
  })

  it('names its step, and reads the result and the claims again when it ends', async () => {
    over = { job: job({ step: 'match', done: 2, total: 5 }) }
    vi.useFakeTimers()
    host = document.body.appendChild(document.createElement('div'))
    root = createRoot(host)
    await act(async () => { root?.render(<Handbook regionId="dom_a" ctx={ctx} onMade={made} />); await vi.advanceTimersByTimeAsync(10) })
    expect(text('-running')).toContain('正在核對每一段的引用 · 第 2 步，共 5 步')
    expect(at('-make')).toBeNull()
    poll = job({ state: 'DONE', status: 'COMPLETE' })
    over = { handbook: book(), job: poll }
    await act(async () => { await vi.advanceTimersByTimeAsync(3100) })
    expect(at('-running')).toBeNull()
    expect(at('-read')).not.toBeNull()
    expect(made).toHaveBeenCalledOnce()
  })

  it('that failed says why, warns of a request that may be charged, and tells the cost of starting over before the press', async () => {
    over = { job: job({ state: 'FAILED', error: 'TIMEOUT', resumable: true, uncertain: true }) }
    await show()
    expect(text('-stopped')).toContain('沒有存成新的長版')
    expect(text('-uncertain')).toBe('上次有一個請求沒有收到結果，可能已經計費。再按一次會重送。')
    expect(text('-restart-note')).toBe('重新開始會丟下上次沒做完的那一份，包括已經付費寫好的正文。正文、引用和問題都會重做，再花一次額度，最多 12 次呼叫。想省額度，請按「接著做」。')
    await press(at('-restart')); await press(at('-agree')); await press(at('-send'))
    expect(sent[0].body).toMatchObject({ restart: true })
  })

  it('goes on at one press under the standing grant, without starting over', async () => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    over = { job: job({ state: 'INTERRUPTED', resumable: true }) }
    await show()
    expect(at('-uncertain')).toBeNull()
    await press(at('-continue'))
    expect(sent[0].body).toEqual({ region_id: 'dom_a', language: 'zh-TW', standing: true, consent: CONSENT })
  })

  it.each([
    ['a source or an answer changed', { scope: 'sha-old' }], ['the service changed', { provider: 'groq' }],
  ])('that stopped before %s says going on is a new version, and shows its plan also under the grant', async (_case, was) => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    over = { handbook: book({ stale_reason: 'source_removed' }), job: job({ state: 'DONE', status: 'COMPLETE', resumable: true, lost: [{ step: 'claims:0', reason: 'TIMEOUT' }], ...was }) }
    await show()
    expect(text('-continue-note')).toContain('「接著做」會做新的一版')
    expect(text('-continue-note')).toContain('最多 12 次呼叫')
    expect(text('-restart')).toBe('再做一次')
    expect(text('-restart-note')).toContain('最多 12 次呼叫')
    expect(text()).not.toContain('想省額度')
    await press(at('-continue'))
    expect(sent).toEqual([])
    expect(text('-plan')).toContain('最多 12 次呼叫')
    await press(at('-send'))
    expect(sent.map((s) => s.body)).toEqual([{ region_id: 'dom_a', language: 'zh-TW', standing: true, consent: CONSENT }])
  })

  it('finds a change made since the page was read, before it goes on under the grant', async () => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    over = { job: job({ state: 'FAILED', error: 'TIMEOUT', resumable: true }) }
    await show()
    expect(text('-continue-note')).toContain('只補沒做完的步驟')
    over = { ...over, preview: { ...PREVIEW, scope: 'sha-new' } }
    await press(at('-continue'))
    expect(sent).toEqual([])
    expect(at('-plan')).not.toBeNull()
  })

  it('starts over under the grant only after its plan was shown', async () => {
    standing = { on: true, paused: false, problem: null, provider: 'qwen' }
    over = { job: job({ state: 'FAILED', error: 'TIMEOUT', resumable: true }) }
    await show()
    await press(at('-restart'))
    expect(sent).toEqual([])
    await press(at('-send'))
    expect(sent[0].body).toMatchObject({ restart: true, standing: true })
  })
})

describe('what stands above the text', () => {
  it('a partial one is not a complete handbook, and says which steps and sources are missing', async () => {
    over = { handbook: book({ status: 'PARTIAL', reasons: [{ code: 'step_lost', step: 'match:0', reason: 'left_out' }, { code: 'partly_read', source_ids: ['b'] }] }) }
    await show()
    expect(text('-partial')).toContain('這不是完整的長版。')
    expect(text('-partial')).toContain('核對引用沒有做完')
    expect(text('-partial')).toContain('只讀了一部分：裝修筆記')
  })

  it('a newer partial one is named beside the complete one on show', async () => {
    over = { handbook: book(), newer_partial: { id: 'hb_2', version: 3, status: 'PARTIAL', at: '2026-12-21T00:00:00Z', reasons: [{ code: 'passages_not_checked' }] } }
    await show()
    expect(text('-newer')).toContain('第 3 版比較新，但不完整')
  })

  it.each([
    ['source_removed', '有來源已移除，請再做一次。'],
    ['source_changed', '來源有變動，可以再做一次。'],
    ['source_personal', '長版是從一份現在屬於個人的檔案寫成的，所以不顯示。可以用其他來源再做一次。'],
  ] as const)('stale: %s', async (stale_reason, line) => {
    over = { handbook: book({ stale_reason }) }
    await show()
    expect(text('-stale')).toContain(line)
    expect(at('-stale')!.contains(at('-make'))).toBe(true)
  })

  it.each([
    ['source_removed', '有來源已移除。'],
    ['source_changed', '來源有變動。'],
    ['source_personal', '長版是從一份現在屬於個人的檔案寫成的，所以不顯示。'],
  ] as const)('stale with too few sources left to make another: %s', async (stale_reason, line) => {
    const replies = [{ question_id: 'q1', question: null, text: '我們談到一個月。', in_handbook: false }]
    over = { preview: { ok: false, error: 'too_few_sources', count: 1, min: 2, max: 12 }, handbook: book({ stale_reason, replies }) }
    await show()
    if (at('-read')) { await press(at('-read')); await press(host!.querySelectorAll('[role="tab"]')[2]) }
    expect(text('-questions')).toContain('這些事只有你知道。')
    expect(text('-questions')).not.toContain('再做一次')
    expect(text('-stale')).toBe(line)
    expect(at('-make')).toBeNull()
    expect(text('-blocked')).toContain('這個區域能用的有 1 份')
  })

  it('a handbook written from a file that is now personal offers no text, and keeps what the person answered', async () => {
    const replies = [{ question_id: 'q1', question: null, text: '我們談到一個月。', in_handbook: true }]
    over = { handbook: book({ stale_reason: 'source_personal', status: 'PARTIAL', passages: [], questions: [], answers: [], replies }) }
    await show()
    expect([at('-read'), at('-partial'), at('-sources'), host!.querySelector('[role="tab"]')]).toEqual([null, null, null, null])
    expect(at('-questions')!.querySelector('textarea')!.value).toBe('我們談到一個月。')
    leave()
    over = { handbook: book({ stale_reason: 'source_personal', passages: [], questions: [], answers: [], replies: [] }) }
    await show()
    expect(at('-questions')).toBeNull()
  })
})

describe('reading', () => {
  it('is one text: no quote panel and no citation mark until a passage is asked about', async () => {
    await read()
    expect(at('-panel')).toBeNull()
    expect(text('-body')).not.toContain('[')
    expect(text('-body')).not.toContain('引用來源的句子')
    expect(why('title'), 'a heading has no button').toBeNull()
  })

  it('a source quote shows the whole sentence, every line above it and its context, and opens the original there', async () => {
    await read()
    const panel = await open('quoted')
    expect(panel.textContent).toContain('引用來源的句子')
    expect(panel.textContent).toContain('已逐字核對：原文有這句話。它是否支持這一段，請看上下文判斷。')
    expect(panel.querySelector('blockquote')?.textContent).toBe('押金收兩個月。')
    expect([...at('-lead-in')!.querySelectorAll('p')].map((p) => p.textContent)).toEqual(['租約要點', '押金'])
    expect(at('-context')!.querySelector('p')?.textContent).toBe('簽約前先談好。押金收兩個月。退租時退還。')
    expect(at('-context')!.querySelector('mark')?.textContent).toBe('押金收兩個月。')
    expect(at('-open-source')?.dataset.go).toBe('src:web%3Ax%2Fy?segment.0002')
    expect(at('-open-source')?.textContent).toBe('看原文這一段')
  })

  it.each([
    ['mine', '你補充的'], ['own', 'Sai 寫的，沒有引用'], ['mixed', '也有 Sai 自己的話'], ['open', '還沒核對引用'],
  ])('a passage of kind %s says %s', async (id, line) => {
    await read()
    const panel = await open(id)
    expect(panel.textContent).toContain(line)
    for (const claim of ['來源說', '已證實', '有根據', '已查證']) expect(panel.textContent).not.toContain(claim)
  })

  it('marks the first place of a quote that stands twice in its context, and says so', async () => {
    const twice = row('text', '押金。', { id: 'twice', marks: ['quotes_source'], citations: [cite({ context: '押金收兩個月。水電另計。押金收兩個月。' })] })
    await read({ handbook: book({ passages: [...PASSAGES(), twice] }) })
    await open('quoted')
    expect(text('-context')).not.toContain('不只一次')
    await open('twice')
    expect(at('-context')!.querySelectorAll('mark')).toHaveLength(1)
    expect(text('-context')).toContain('出現不只一次')
  })

  it('its headings stand below the heading of the section', async () => {
    await read({ handbook: book({ passages: [row('heading', '# 書名'), row('heading', '## 章'), row('heading', '### 節'), row('heading', '#### 小節')] }) })
    expect([...at('-body')!.querySelectorAll('h1,h2,h3,h4,h5,h6')].map((h) => `${h.tagName} ${h.textContent}`)).toEqual(['H4 書名', 'H5 章', 'H6 節', 'H6 小節'])
  })

  it('removed neighbours are one line without a button', async () => {
    await read()
    expect([...host!.querySelectorAll('[data-testid="v85-handbook-removed"]')].map((p) => p.textContent)).toEqual(['來源已移除'])
    expect(why('gone1')).toBeNull()
  })

  it('a source that is gone keeps its quote out of reach of the original', async () => {
    const b = book()
    await read({ handbook: { ...b, sources: [{ ...b.sources[0], title: null, available: false }, b.sources[1]] } })
    await open('quoted')
    expect(text('-quote')).toContain('來源已移除')
    expect(at('-open-source')).toBeNull()
  })

  it('each item of a list and row of a table opens its own panel, one at a time', async () => {
    await read()
    const item = await open('l1')
    expect(item.closest('li')?.textContent).toContain('看水電')
    expect(item.compareDocumentPosition(host!.querySelector('li li')!) & Node.DOCUMENT_POSITION_FOLLOWING, 'before the nested items').toBeTruthy()
    const line = await open('t1')
    expect(line.closest('table')?.textContent).toContain('兩個月')
    expect(host!.querySelectorAll('[data-testid="v85-handbook-panel"]')).toHaveLength(1)
    await press(why('t1'))
    expect(at('-panel')).toBeNull()
  })

  it('Back from the original finds the passage open and its link in focus', async () => {
    vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => undefined)
    await read()
    await open('quoted')
    await press(at('-open-source'))
    leavePage('src:web%3Ax%2Fy?segment.0002', '#quote')
    leave()
    returnFrom('#quote')
    await show()
    expect(at('-panel')).not.toBeNull()
    expect(document.activeElement).toBe(at('-open-source'))
  })
})

const tab = (name: string) => [...host!.querySelectorAll('[role="tab"]')].find((t) => t.textContent?.includes(name))

describe('sources and questions', () => {
  it('lists how much of each source was read, and each unused one with its reason', async () => {
    await read()
    await press(tab('來源'))
    expect(text('-sources')).toContain('4 段引用了它 · 全文 900 字')
    expect(text('-sources')).toContain('讀 1200 / 5000 字')
    expect(text('-sources')).toContain('核對了 6 句引用。5 句和原文逐字相符')
    expect(text('-not-used')).toContain('裝修筆記沒有段落引用它。')
  })

  it('a new version keeps the text being typed and opens none of its passages by itself', async () => {
    vi.useFakeTimers()
    const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
    const click = async (el: Element | null | undefined) => { act(() => (el as HTMLElement).click()); await wait(10) }
    over = { handbook: book(), job: job() }
    host = document.body.appendChild(document.createElement('div'))
    root = createRoot(host)
    act(() => root?.render(<Handbook regionId="dom_a" ctx={ctx} onMade={made} />))
    await wait(10)
    await click(at('-read')); await click(why('quoted'))
    expect(at('-panel')).not.toBeNull()
    await click(tab('只有你知道的事'))
    const box = () => host!.querySelector<HTMLTextAreaElement>('[data-question-id="q2"] textarea')!
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box(), '十月')
      box().dispatchEvent(new Event('input', { bubbles: true }))
    })
    poll = job({ state: 'DONE', status: 'COMPLETE' })
    over = { handbook: book({ id: 'hb_9', version: 3 }), job: poll }
    await wait(3100)
    expect(text('-meta')).toContain('第 3 版')
    expect(box().value).toBe('十月')
    await click(tab('內文'))
    expect(at('-panel')).toBeNull()
  })

  it('sends only the changed answers, keeps a draft across tabs, and says an answer waits for the next run', async () => {
    await read()
    await press(tab('只有你知道的事'))
    expect(text('-questions')).toContain('你補充的')
    const box = () => host!.querySelector<HTMLTextAreaElement>('[data-question-id="q2"] textarea')!
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box(), '十月一日')
      box().dispatchEvent(new Event('input', { bubbles: true }))
    })
    await press(tab('內文')); await press(tab('只有你知道的事'))
    expect(box().value).toBe('十月一日')
    over = { handbook: book({ replies: [...book().replies, { question_id: 'q2', question: '哪一天開幕？', text: '十月一日', in_handbook: false }] }) }
    await press(at('-save'))
    expect(sent).toEqual([{ url: expect.stringContaining('/v1/library/handbook/hb_1/answers') as string, body: { answers: [{ question_id: 'q2', text: '十月一日' }] } }])
    expect(text('-waiting')).toContain('再做一次才會寫進去')
  })

  it('keeps what is typed while the answers are being saved', async () => {
    await read()
    await press(tab('只有你知道的事'))
    type('q2', '十月')
    let arrive: (r: Response) => void = () => undefined
    answered = () => new Promise((done) => { arrive = done })
    await press(at('-save'))
    type('q1', '談到半個月。'); type('q2', '十月一日')
    const saved = book({ replies: [...book().replies, { question_id: 'q2', question: '哪一天開幕？', text: '十月', in_handbook: false }] })
    over = { handbook: saved }
    arrive(json({ handbook: saved }))
    await settle()
    expect([typed('q1'), typed('q2')]).toEqual(['談到半個月。', '十月一日'])
    expect(at('-save')).toHaveProperty('disabled', false)
  })

  it('keeps the saved answers on screen when the page cannot be read again, and says so', async () => {
    await read()
    await press(tab('只有你知道的事'))
    type('q2', '十月一日')
    answered = () => json({ handbook: book({ replies: [...book().replies, { question_id: 'q2', question: '哪一天開幕？', text: '十月一日', in_handbook: false }] }) })
    over = null
    await press(at('-save'))
    expect(typed('q2')).toBe('十月一日')
    expect(text('-waiting')).toContain('再做一次才會寫進去')
    expect(at('-save')).toHaveProperty('disabled', true)
    expect(text('-unread')).toContain('沒有更新成功')
  })
})

describe('blocksOf', () => {
  const p = (kind: HandbookPassage['kind'], block: number, value: string, removed = false) => row(kind, value, { block, marks: [removed ? 'removed' : 'sai'] })
  const contents = (...rows: HandbookPassage[]) => blocksOf(rows, '移除').map((b) => b.content)

  it('joins a list and a table, and keeps their shape around a removed row', () => {
    expect(contents(p('list', 1, '- 甲'), p('list', 1, '', true), p('list', 1, '  - 乙'))).toEqual(['- 甲\n- 移除\n  - 乙'])
    expect(contents(p('table_head', 2, '| a | b |\n| --- | --- |'), p('table', 2, '', true), p('table', 2, '| 1 | 2 |'))).toEqual(['| a | b |\n| --- | --- |\n| 移除 |\n| 1 | 2 |'])
  })

  it('keeps a table whole when its removed header follows a removed passage', () => {
    const gone = p('text', 1, '', true)
    expect(contents(gone, p('table_head', 2, '', true), p('table', 2, '', true), p('table', 2, '| 1 | 2 |'))).toEqual(['移除', '| 移除 | |\n| --- | --- |\n| 1 | 2 |'])
    expect(contents(gone, p('table_head', 2, '', true), p('table', 2, '', true))).toEqual(['移除'])
  })

  it('stands a text apart from the list under it, and a row apart when its header is in no block', () => {
    expect(contents(p('text', 1, '先看：'), p('list', 1, '- 甲'))).toEqual(['先看：', '- 甲'])
    expect(contents(p('table', 3, '| 1 | 2 |'), p('table', 3, '| 3 | 4 |'))).toEqual(['| 1 | 2 |', '| 3 | 4 |'])
  })

  it('knows the passage at each line, also after a text of several lines', () => {
    const [block] = blocksOf([p('list', 1, '- 甲\n  續'), p('list', 1, '- 乙')], '移除')
    expect([...block.at].map(([line, q]) => [line, q.text])).toEqual([[1, '- 甲\n  續'], [3, '- 乙']])
  })
})
