/**
 * @vitest-environment happy-dom
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import type { LibraryContext } from './LibraryScreens'
import { ReorgScreen } from './ReorgScreen'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
afterEach(() => {
  act(() => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

async function draw(resend: number | undefined, extra: Record<string, unknown> = {}, jobs: unknown[] = []) {
  await setAppLocale('zh-TW')
  const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('/v1/library/reorganize/preview')
    ? json({ ok: true, purpose: 'library_reorg', provider: 'qwen', chain: ['qwen-a'], source_ids: ['a'], count: 1, head_chars: 300, scope: 's', batch_size: 8, batches: 1, retries_per_batch: 2, max_calls: 3, resend_batches: resend, ...extra })
    : json({ ok: true, jobs })))
  const lib = { proposals: [], setProposals: vi.fn(), refresh: vi.fn(), source: () => undefined }
  const el = document.createElement('div')
  document.body.appendChild(el)
  root = createRoot(el)
  await act(async () => { root?.render(<ReorgScreen ctx={{ lib } as unknown as LibraryContext} />) })
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
  return el
}

it('says before the consent how many batches of a stopped run may be paid for and go out again', async () => {
  const el = await draw(2)
  const warn = el.querySelector('[data-testid="v85-reorg-resend"]')
  expect(warn?.getAttribute('data-count')).toBe('2')
  expect(warn?.textContent).toContain('有 2 批可能已付費，會再送一次')
  const all = Array.from(el.querySelector('[data-testid="v85-reorg-consent"]')?.children ?? [])
  expect(all.indexOf(warn as Element)).toBeLessThan(all.findIndex((c) => c.querySelector('[data-testid="v85-reorg-agree"]')))
})

it.each([0, undefined])('shows no resend line when the preview counts %s', async (count) => {
  expect((await draw(count)).querySelector('[data-testid="v85-reorg-resend"]')).toBeNull()
  expect(document.querySelector('[data-testid="v85-reorg-plan"]')).toBeTruthy()
})

it('names the sources another job holds, and the counts above cover only this run', async () => {
  const held = [
    { source_id: 'h1', job_id: 'ljob_old', job_state: 'WAITING_APPROVAL' },
    { source_id: 'h2', job_id: 'ljob_run', job_state: 'RUNNING' },
  ]
  const el = await draw(0, { held })
  expect(el.querySelector('[data-testid="v85-reorg-plan"]')?.getAttribute('data-max-calls')).toBe('3')
  const box = el.querySelector('[data-testid="v85-reorg-held"]')
  expect(box?.getAttribute('data-count')).toBe('2')
  expect(box?.textContent).toContain('另外 2 份來源在別的整理工作裡，這次不送')
  const rows = Array.from(box?.querySelectorAll('li') ?? [])
  expect(rows.map((li) => li.getAttribute('data-job-id'))).toEqual(['ljob_old', 'ljob_run'])
  expect(rows[0].textContent).toBe('h1：由整理工作 ljob_old 處理（等你決定）')
  expect(box?.textContent).toContain('停下的工作會在這次的來源都問過一次之後，下一次按整理時接著跑')
})

it('shows no held list when nothing is held, and no resume line when every holder still runs', async () => {
  expect((await draw(0, { held: [] })).querySelector('[data-testid="v85-reorg-held"]')).toBeNull()
  act(() => root?.unmount())
  root = null
  const box = (await draw(0, { held: [{ source_id: 'h', job_id: 'ljob_run', job_state: 'PENDING' }] })).querySelector('[data-testid="v85-reorg-held"]')
  expect(box?.textContent).not.toContain('接著跑')
})

const stopped = { v: 2, id: 'ljob_old', state: 'WAITING_APPROVAL', reason: 'token_budget', batches: [{ source_ids: ['h1', 'h2'], status: 'pending' }] }

it('a stopped job whose sources the next press leaves out says it waits for the other sources', async () => {
  const held = ['h1', 'h2'].map((source_id) => ({ source_id, job_id: 'ljob_old', job_state: 'WAITING_APPROVAL' }))
  const el = await draw(0, { held }, [stopped])
  const text = el.querySelector('[data-testid="v85-reorg-without"] p')?.textContent
  expect(text).toBe('有 2 份來源沒有取得建議。它們留在這個工作裡，下一次按整理不送它們，只送下方同意卡片上的其他來源。那些來源都問過一次之後，再按一次整理，這個工作就接著跑。')
  expect(el.querySelector('[data-testid="v85-reorg-go"]')?.textContent).toBe('送出並取得提議')
})

it('a stopped job the next press resumes says the press handles only its sources', async () => {
  const el = await draw(0, { source_ids: ['h1', 'h2'], count: 2, held: [] }, [stopped])
  expect(el.querySelector('[data-testid="v85-reorg-without"] p')?.textContent).toBe('有 2 份來源沒有取得建議。再按一次整理，只會處理這些來源。')
  expect(el.querySelector('[data-testid="v85-reorg-go"]')?.textContent).toBe('整理剩下的來源')
})

const running = { v: 2, id: 'ljob_run', state: 'RUNNING', batches: [{ source_ids: ['a'], status: 'pending' }] }
const poll = () => act(async () => { await new Promise((r) => setTimeout(r, 900)) })
const jobState = (el: HTMLElement) => el.querySelector('[data-testid="v85-reorg-job"]')?.getAttribute('data-state')
/** Answers each poll of the job with the next item: a thrown error, or a status and body. */
function answerPolls(answers: (Error | [number, unknown])[]) {
  const polls = { count: 0 }
  const rest = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (!String(input).endsWith(`/jobs/${running.id}`)) return rest(input, init)
    const next = answers[Math.min(polls.count++, answers.length - 1)]
    if (next instanceof Error) throw next
    return { ok: next[0] < 400, status: next[0], json: async () => next[1] }
  }))
  return polls
}

it('a poll that cannot reach the runtime tries again, and the run ends when the runtime says so', async () => {
  const el = await draw(0, {}, [running])
  const polls = answerPolls([new TypeError('Failed to fetch'), [200, { job: { ...running, state: 'SUCCEEDED', batches: [{ source_ids: ['a'], status: 'done' }] } }]])
  await poll()
  expect(polls.count).toBe(1)
  expect(jobState(el)).toBe('RUNNING')
  expect(el.querySelector('[role="alert"]')).toBeNull()
  await poll()
  expect(jobState(el)).toBe('SUCCEEDED')
  await poll()
  expect(polls.count, 'a finished run is not polled').toBe(2)
})

it.each([[404, 0], [500, 1]])('a poll answered %i stops the polling and no longer shows a running job', async (status, alerts) => {
  const el = await draw(0, {}, [running])
  const polls = answerPolls([[status, { ok: false, error: 'x' }]])
  await poll()
  await poll()
  expect(polls.count).toBe(1)
  expect(jobState(el)).toBeUndefined()
  expect(el.querySelectorAll('[role="alert"]')).toHaveLength(alerts)
})

it.each([[1, '還有來源沒有整理，但現在不能送出'], [0, '沒有需要整理的地方。'], [undefined, '沒有需要整理的地方。']])('with nothing to send and %s waiting it says so', async (busy, text) => {
  const el = await draw(0, { count: 0, source_ids: [], busy })
  expect(el.querySelector('[data-testid="v85-reorg-none"]')?.textContent).toContain(text)
})

it.each([['file_unreadable', '讀得到之後，Sai 會自動接著整理'], ['waits_for_model', '剩下的來源還沒有送出。可以回答之後，Sai 會自動接著整理']])('says why a run waits: %s', async (reason, text) => {
  const el = await draw(0, {}, [{ ...running, state: 'PENDING', reason }])
  expect(el.querySelector('[data-testid="v85-reorg-job-reason"]')?.textContent).toContain(text)
})

it('says before the consent that every source was asked before and would be paid for again', async () => {
  expect((await draw(0, { asked_before: 1 })).querySelector('[data-testid="v85-reorg-asked"]')?.textContent).toBe('這 1 份來源之前問過，模型沒有給建議。再送一次會再計費。')
  act(() => root?.unmount())
  root = null
  expect((await draw(0, { count: 2, source_ids: ['a', 'b'], asked_before: 1 })).querySelector('[data-testid="v85-reorg-asked"]')).toBeNull()
})

/** Records each POST and answers the ones whose path ends with a key of `replies`. */
function answerPosts(replies: Record<string, [number, unknown]>) {
  const sent: { path: string; body: unknown }[] = []
  const rest = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method !== 'POST') return rest(input, init)
    const path = new URL(String(input), 'http://sai.test').pathname
    sent.push({ path, body: JSON.parse(String(init.body)) })
    const [status, body] = Object.entries(replies).find(([end]) => path.endsWith(end))?.[1] ?? [404, {}]
    return { ok: status < 400, status, json: async () => body }
  }))
  return sent
}
const click = (node: Element | null) => act(async () => { (node as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
const retryButton = (el: HTMLElement) => el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-retry"]')

it.each([['PARTIAL', 'request_sent_no_answer: it may have been charged; not resent'], ['FAILED', 'batches_failed'], ['WAITING_APPROVAL', 'provider_unavailable']])('a job that stopped as %s (%s) can be retried', async (state, reason) => {
  const el = await draw(0, {}, [{ ...stopped, state, reason, retryable: true, resend_batches: 1 }])
  expect(retryButton(el)?.previousElementSibling?.textContent).toContain('有 1 批可能已付費，會再送一次')
  const sent = answerPosts({ '/v1/library/jobs/ljob_old/retry': [200, { job: { ...stopped, state: 'PENDING', reason: null } }] })
  await click(retryButton(el))
  expect(sent).toEqual([{ path: '/v1/library/jobs/ljob_old/retry', body: {} }])
  expect(jobState(el)).toBe('PENDING')
  expect(retryButton(el)).toBeNull()
})

it.each(['calls_used_up', 'batches_failed'])('a job the runtime calls not retryable (%s) has no retry, because only a new consent can pay for it', async (reason) => {
  const el = await draw(0, { held: [] }, [{ ...stopped, reason, retryable: false, resend_batches: 0 }])
  expect(retryButton(el)).toBeNull()
  expect(el.querySelector('[data-testid="v85-reorg-go"]')?.textContent).toBe('整理剩下的來源')
})

it('an older stopped job in the held list is retried from there, once per job', async () => {
  const held = ['h1', 'h2'].map((source_id) => ({ source_id, job_id: 'ljob_old', job_state: 'PARTIAL', retryable: true, resend_batches: 2 }))
  const el = await draw(0, { held: [...held, { source_id: 'h3', job_id: 'ljob_run', job_state: 'RUNNING' }] })
  const buttons = el.querySelectorAll('[data-testid="v85-reorg-held-retry"]')
  expect(buttons).toHaveLength(1)
  expect(buttons[0].previousElementSibling?.textContent, 'the person reads it before the press').toBe('有 2 批可能已付費，會再送一次。之前已送出並計入呼叫次數，但沒有留下結果。')
  const sent = answerPosts({ '/v1/library/jobs/ljob_old/retry': [200, { job: { ...stopped, state: 'RUNNING', reason: null } }] })
  await click(buttons[0])
  expect(sent.map((s) => s.path)).toEqual(['/v1/library/jobs/ljob_old/retry'])
  expect(jobState(el)).toBe('RUNNING')
})

it('a held job whose authorization is spent or revoked has no retry button', async () => {
  const el = await draw(0, { held: [{ source_id: 'h1', job_id: 'ljob_old', job_state: 'PARTIAL', retryable: false, resend_batches: 0 }] })
  expect(el.querySelector('[data-testid="v85-reorg-held"]')).toBeTruthy()
  expect(el.querySelector('[data-testid="v85-reorg-held-retry"]')).toBeNull()
})

it('a retry that sends nothing again has no warning', async () => {
  const el = await draw(0, {}, [{ ...stopped, state: 'FAILED', reason: 'provider_unavailable', retryable: true, resend_batches: 0 }])
  expect(retryButton(el)).toBeTruthy()
  expect(el.querySelector('[data-testid="v85-reorg-retry-resend"]')).toBeNull()
})

it.each([
  [{ provider: 'local_openai_compatible', chain: ['qwen2.5:7b'] }, '送給 qwen2.5:7b（本機）。'],
  [{ provider: 'local_openai_compatible', chain: ['a', 'b'] }, '送給 a（本機）（這個服務模型鏈裡的任一模型：a → b）。'],
  [{ provider: 'local_openai_compatible', chain: [], model: 'a' }, '送給 a（本機）。'],
  [{ provider: 'qwen', chain: ['qwen-a'] }, '（這個服務模型鏈裡的任一模型：qwen-a）。'],
])('the consent names the engine as the other screens do: %j', async (extra, words) => {
  expect((await draw(0, extra)).querySelector('[data-testid="v85-reorg-disclosure"]')?.textContent).toContain(words)
})

it('a retry refused because another job has the sources says so', async () => {
  const el = await draw(0, {}, [{ ...stopped, state: 'FAILED', reason: 'batches_failed', retryable: true }])
  answerPosts({ '/retry': [409, { ok: false, error: 'sources_held' }] })
  await click(retryButton(el))
  expect(el.querySelector('[role="alert"]')?.textContent).toBe('另一個整理工作正在處理這些來源，所以沒有重試。')
  expect(jobState(el)).toBe('FAILED')
})

it('the consent can allow fewer calls than the preview, never more and never none', async () => {
  const el = await draw(0)
  const input = el.querySelector<HTMLInputElement>('input[data-testid="v85-reorg-calls"], [data-testid="v85-reorg-calls"] input')!
  const go = el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-go"]')!
  const type = (value: string) => act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(input.value).toBe('3')
  await click(el.querySelector('input[data-testid="v85-reorg-agree"], [data-testid="v85-reorg-agree"] input'))
  for (const wrong of ['4', '0', '', '1.5']) {
    await type(wrong)
    expect(go.disabled, wrong).toBe(true)
  }
  await type('1')
  expect(go.disabled).toBe(false)
  const sent = answerPosts({ '/v1/library/grants': [201, { grant: { id: 'grant_1' } }], '/v1/library/jobs': [201, { job: { ...running, grant_id: 'grant_1' } }] })
  await click(go)
  expect(sent[0]).toMatchObject({ path: '/v1/library/grants', body: { max_calls: 1 } })
})

it('the paragraph rule of the consent card leaves error and note lines their own colour', () => {
  const css = readFileSync(join(__dirname, 'library.css'), 'utf8')
  const selectors = [...css.matchAll(/(?:^|})\s*([^{}]+)\{[^{}]*color:var\(--t2\)[^{}]*\}/g)].flatMap((m) => m[1].split(/,(?=\.v84r)/)).filter((s) => s.includes('.lconsent p'))
  expect(selectors).toEqual(['.v84r .lconsent p:where(:not(.lerr,.why))'])
})
