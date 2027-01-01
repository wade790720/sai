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
  expect(rows[0].textContent).toBe('標題讀不到的來源（可能已經刪除，或檔案暫時讀不到）：由整理工作 ljob_old 處理（等你決定）')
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

it('says how many sources wait for their file, and that an answer already paid for is not sent again', async () => {
  const answered = { source_ids: ['b', 'c', 'gone'], skipped: ['gone'], status: 'answered', reason: null }
  const line = (el: HTMLElement, id: string) => el.querySelector(`[data-testid="v85-reorg-${id}"]`)?.textContent
  const waits = { ...running, state: 'PENDING', reason: 'file_unreadable' }
  let el = await draw(0, {}, [{ ...waits, batches: [...running.batches, answered] }])
  expect(line(el, 'job-reason')).toContain('有 1 份來源的檔案暫時讀不到，還沒有送出')
  expect(line(el, 'answer-waits')).toContain('有 2 份來源的建議還沒有寫入。模型已經回答，但電腦上的檔案暫時讀不到或寫不進去')
  expect(el.querySelector('[data-testid="v85-reorg-job"] em')?.textContent).not.toBe('完成')
  act(() => root?.unmount())
  root = null
  el = await draw(0, {}, [{ ...waits, batches: [answered] }])
  expect([line(el, 'job-reason'), line(el, 'answer-waits')]).toEqual([undefined, expect.stringContaining('不會再送出')])
})

it('does not say that a source was not sent when the answer about it is saved', async () => {
  const answered = { source_ids: ['b'], skipped: [], status: 'answered', reason: null }
  const el = await draw(0, {}, [{ ...stopped, batches: [...stopped.batches, answered] }])
  expect(el.querySelector('[data-source-id="b"]')?.getAttribute('data-reason')).toBe('answer_waits')
  expect(el.querySelector('[data-testid="v85-reorg-answer-waits"]')?.textContent).toContain('有 1 份來源的建議還沒有寫入')
})

const older = { ...stopped, state: 'FAILED', reason: 'batches_failed', retryable: true, resend_batches: 0,
  batches: [{ source_ids: ['b'], skipped: [], status: 'answered', reason: null, calls: 1 }] }

it('says that a retry only writes the answers an older version left, and asks for no consent', async () => {
  const el = await draw(0, { saved_job: 'ljob_old' }, [older])
  expect(el.querySelector('[data-testid="v85-reorg-without"] p')?.textContent).toBe('模型的答案已經存好，還沒有寫入。按重試就會寫入，不會再送出，也不會再計費。')
  expect(el.textContent).not.toMatch(/可能已經計費|自動寫入|計費的模型呼叫/)
  for (const id of ['consent', 'answer-waits', 'saved', 'retry-resend']) expect(el.querySelector(`[data-testid="v85-reorg-${id}"]`), id).toBeNull()
  expect(el.querySelector('[role="alert"]')).toBeNull()
  expect(retryButton(el)).toBeTruthy()
})

it('offers that retry also when the job on the screen is another one', async () => {
  const el = await draw(0, { saved_job: 'ljob_old', provider: null })
  expect(el.querySelector('[role="alert"]')).toBeNull()
  expect(el.querySelector('[data-testid="v85-reorg-consent"]')).toBeNull()
  expect(el.querySelector('[data-testid="v85-reorg-saved"] p')?.textContent).toContain('不會再送出')
  const sent = answerPosts({ '/v1/library/jobs/ljob_old/retry': [200, { job: { ...older, state: 'PENDING', reason: null } }] })
  await click(el.querySelector('[data-testid="v85-reorg-saved-retry"]'))
  expect(sent.map((s) => s.path)).toEqual(['/v1/library/jobs/ljob_old/retry'])
})

it('keeps the consent, and does not call the rest sent, when an older job also has a request to send', async () => {
  const el = await draw(0, { saved_job: null }, [{ ...older, batches: [...older.batches, ...stopped.batches] }])
  expect(el.querySelector('[data-testid="v85-reorg-consent"]')).toBeTruthy()
  expect([...el.querySelectorAll('[data-testid="v85-reorg-without"] li')].map((li) => li.getAttribute('data-reason'))).toEqual(['answer_waits', 'not_run', 'not_run'])
  expect(el.querySelector('[data-testid="v85-reorg-answer-waits"]')).toBeNull()
})

it.each([[1, ['a']], [1, ['a', 'b']]])('says before the consent how many sources (%i of %j) were asked before and are paid for again', async (asked, ids) => {
  const line = (await draw(0, { count: ids.length, source_ids: ids, asked_before: asked })).querySelector('[data-testid="v85-reorg-asked"]')
  expect(line?.textContent).toBe('有 1 份來源之前問過，模型沒有給建議。再送一次會再計費。')
})

it('says before 重試 how many sources of the job were asked before', async () => {
  const el = await draw(0, {}, [{ ...stopped, state: 'WAITING_APPROVAL', reason: 'provider_unavailable', retryable: true, resend_batches: 0, asked_before: 2 }])
  expect(retryButton(el)?.previousElementSibling?.textContent).toBe('有 2 份來源之前問過，模型沒有給建議。再送一次會再計費。')
})

it('does not call a source of a batch that never went out possibly billed', async () => {
  const batch = { reason: null, proposals: 0, missing: [], skipped: [] }
  const el = await draw(0, {}, [{ ...stopped, state: 'PARTIAL', reason: 'request_sent_no_answer: it may have been charged; not resent', batches: [
    { ...batch, status: 'ambiguous', reason: 'ambiguous', source_ids: ['lost'] }, { ...batch, status: 'pending', source_ids: ['waiting'] }] }])
  expect([...el.querySelectorAll('[data-testid="v85-reorg-without"] li')].map((li) => li.getAttribute('data-reason'))).toEqual(['ambiguous', 'not_run'])
})

it('says how many sources this run leaves out because they cannot be sent now', async () => {
  expect((await draw(0, { busy: 2 })).querySelector('[data-testid="v85-reorg-busy"]')?.textContent).toContain('另外有 2 份來源現在不能送出，這次不會整理')
  act(() => root?.unmount())
  root = null
  expect((await draw(0, { busy: 2 }, [{ ...running, state: 'PENDING', reason: 'file_unreadable' }])).querySelector('[data-testid="v85-reorg-busy"]'), 'the job that waits for them sends them').toBeNull()
})

it.each([
  ['unread', 1, '其中 1 份的檔案現在讀不到，這次先不送。讀得到之後，同一個工作會自動送出。'],
  ['later', 2, '另外有 2 份來源之前問過，還沒有歸屬，這次不送。'],
])('says before the consent what happens to the sources that are %s', async (key, count, text) => {
  const el = await draw(0, { [key]: count })
  expect(el.querySelector(`[data-testid="v85-reorg-${key}"]`)?.textContent).toContain(text)
  act(() => root?.unmount())
  root = null
  expect((await draw(0, { [key]: 0 })).querySelector(`[data-testid="v85-reorg-${key}"]`)).toBeNull()
})

it('does not say a source changed when its file could not be read', async () => {
  const done = { status: 'done', reason: null, proposals: 0, missing: [], source_ids: ['lost', 'edited'], skipped: ['lost', 'edited'], unread: ['lost'] }
  const el = await draw(0, {}, [{ ...stopped, state: 'SUCCEEDED', reason: null, batches: [done], titles: { lost: '甲', edited: '乙' } }])
  expect([...el.querySelectorAll('[data-testid="v85-reorg-without"] li')].map((li) => li.textContent)).toEqual([
    '甲：途中讀不到檔案，所以沒有建議。讀得到之後，要再按一次整理', '乙：來源在你同意之後變了，沒有送出'])
})

it('names each source of a job by its title, and never by its id', async () => {
  const known = 'source.ingest.col_w1-0000', unknown = 'source.ingest.col_w2-0000'
  const job = { ...stopped, batches: [{ source_ids: [known, unknown], status: 'pending' }], titles: { [known]: '產後飲食筆記' } }
  const el = await draw(0, { excluded_ids: [unknown] }, [job])
  expect([...el.querySelectorAll('[data-testid="v85-reorg-without"] li')].map((li) => li.textContent?.split('：')[0])).toEqual([
    '產後飲食筆記', '標題讀不到的來源（可能已經刪除，或檔案暫時讀不到）'])
  expect(el.textContent).not.toContain('source.ingest')
  await act(async () => { await setAppLocale('en') })
  expect(el.textContent).toContain('Source whose title cannot be read')
  expect(el.textContent).not.toContain('source.ingest')
})

it('does not say that a source changed when this run did not take it', async () => {
  const done = { status: 'done', reason: null, proposals: 0, missing: [] }
  const job = { ...stopped, state: 'SUCCEEDED', reason: null, inputs: { sources: [{ id: 'edited' }, { id: 'sent' }] }, titles: { edited: '甲', behind: '乙', sent: '丙' }, batches: [
    { ...done, source_ids: ['edited', 'behind', 'sent'], skipped: ['edited', 'behind', 'sent'] },
    { ...done, source_ids: ['sent'], skipped: [] }] }
  const el = await draw(0, {}, [job])
  expect([...el.querySelectorAll('[data-testid="v85-reorg-without"] li')].map((li) => li.textContent)).toEqual([
    '甲：來源在你同意之後變了，沒有送出', '乙：沒有列入這次整理，所以沒有送出'])
})

it('says how many sources this run sends and how many are left for a later press', async () => {
  const over = () => document.querySelector('[data-testid="v85-reorg-over"]')
  await draw(0, { count: 120, over: 7 })
  expect(over()?.textContent).toBe('這次處理 120 份。另外還有 7 份沒有列入，要之後再按一次整理。')
  await act(async () => { await setAppLocale('en') })
  expect(over()?.textContent).toBe('Sources in this run: 120. Left for later: 7. Organize again after this run to send them.')
  act(() => root?.unmount())
  root = null
  await draw(0, { over: 0 })
  expect(over()).toBeNull()
})

it.each([
  [1, '這個次數包含開始時的 1 次呼叫'],
  [2, '這個次數包含每個工作開始時的 1 次呼叫，共 2 次'],
])('says that the run asks %s time(s) for region names', async (naming_calls, text) => {
  expect((await draw(0, { naming_calls })).querySelector('[data-testid="v85-reorg-plan"]')?.textContent).toContain(text)
})

it('a job that waits for a model takes a press with the service chosen now', async () => {
  const el = await draw(0, { provider: 'openai', chain: ['gpt-a'] }, [{ ...running, state: 'PENDING', reason: 'waits_for_model' }])
  const go = el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-go"]')
  expect(go?.disabled, 'only after the consent').toBe(true)
  await click(el.querySelector('[data-testid="v85-reorg-agree"]'))
  expect(go?.disabled).toBe(false)
  const sent = answerPosts({ '/v1/library/grants': [201, { grant: { id: 'grant_new' } }], '/v1/library/jobs': [201, { job: { ...running, state: 'PENDING', reason: null, grant_id: 'grant_new' } }] })
  await click(go)
  expect(sent.map((s) => s.path)).toEqual(['/v1/library/grants', '/v1/library/jobs'])
  expect(sent[0].body).toMatchObject({ consent: { provider: 'openai', chain: ['gpt-a'] } })
  expect(el.querySelector('[data-testid="v85-reorg-joined"]')).toBeNull()
  expect(go?.disabled, 'it runs now').toBe(true)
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
  [{ provider: 'local_openai_compatible', local: true, chain: ['qwen2.5:7b'] }, '送給 qwen2.5:7b（本機）。'],
  [{ provider: 'local_openai_compatible', local: true, chain: ['a', 'b'] }, '送給 a（本機）（這個服務模型鏈裡的任一模型：a → b）。'],
  [{ provider: 'local_openai_compatible', local: true, chain: [], model: 'a' }, '送給 a（本機）。'],
  [{ provider: 'local_openai_compatible', local: false, chain: ['a'] }, '送給 a。'],
  [{ provider: 'qwen', chain: ['qwen-a'] }, '（這個服務模型鏈裡的任一模型：qwen-a）。'],
])('the consent names the engine as the other screens do: %j', async (extra, words) => {
  expect((await draw(0, extra)).querySelector('[data-testid="v85-reorg-disclosure"]')?.textContent).toContain(words)
})

it.each([
  ['local_openai_compatible', true, '要交給本機的模型'], ['local_openai_compatible', false, '要送出這台電腦'],
  ['qwen', undefined, '要送出這台電腦'], ['qwen', true, '要交給本機的模型'],
])('the consent for %s, local %s, says %s', async (provider, local, line) => {
  const el = await draw(0, { provider, local })
  expect(el.querySelector('[data-testid="v85-reorg-where-to"]')?.textContent).toBe(line)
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

const agree = (el: HTMLElement) => click(el.querySelector('input[data-testid="v85-reorg-agree"], [data-testid="v85-reorg-agree"] input'))
const timesLine = (el: HTMLElement, id = 'times') => el.querySelector(`[data-testid="v85-reorg-${id}"]`)?.textContent
/** The runtime now answers the preview with this number. */
function laterPreview(times: number) {
  const rest = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const got = await rest(input, init)
    return String(input).includes('/reorganize/preview') ? { ...got, json: async () => ({ ...await got.json(), asked_before: 1, asked_times: times }) } : got
  }))
}

it.each(['grants', 'jobs'])('a consent another window outdated is refused (%s), and the screen shows the new number before it can be given again', async (refuses) => {
  const el = await draw(0, { asked_before: 0, asked_times: 0 })
  expect(timesLine(el)).toBeUndefined()
  await agree(el)
  const refused: [number, unknown] = [409, { ok: false, error: 'consent_mismatch' }]
  const sent = answerPosts({ '/v1/library/grants': refuses === 'grants' ? refused : [201, { grant: { id: 'grant_1' } }], '/v1/library/jobs': refused })
  laterPreview(3)
  await click(el.querySelector('[data-testid="v85-reorg-go"]'))
  expect(sent[0].body).toMatchObject({ consent: { scope: 's', asked_times: 0 } })
  expect(timesLine(el)).toBe('這次的來源之前已經送出 3 次（一批算一次）。')
  expect(el.querySelector('[role="alert"]')?.textContent).toBe('來源清單、模型服務或送出過的次數在你看過之後變了，所以沒有送出。請看過新的說明，再決定一次。')
  expect(el.querySelector<HTMLButtonElement>('[data-testid="v85-reorg-go"]')?.disabled, 'the consent starts again').toBe(true)
  await agree(el)
  await click(el.querySelector('[data-testid="v85-reorg-go"]'))
  expect(sent.filter((s) => s.path === '/v1/library/grants').at(-1)?.body).toMatchObject({ consent: { asked_times: 3 } })
})

it('重試 names the number it showed, and a refused one reads the job and the consent again', async () => {
  const el = await draw(0, { asked_times: 1 }, [{ ...stopped, state: 'PARTIAL', reason: 'x', retryable: true, resend_batches: 1, asked_times: 1 }])
  expect(timesLine(el, 'retry-times')).toContain('1 次')
  const sent = answerPosts({ '/v1/library/jobs/ljob_old/retry': [409, { ok: false, error: 'consent_mismatch' }] })
  const rest = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => String(input).endsWith('/jobs/ljob_old')
    ? { ok: true, status: 200, json: async () => ({ job: { ...stopped, state: 'PARTIAL', reason: 'x', retryable: true, resend_batches: 1, asked_times: 2 } }) } : rest(input, init)))
  laterPreview(2)
  await click(retryButton(el))
  expect(sent).toEqual([{ path: '/v1/library/jobs/ljob_old/retry', body: { asked_times: 1 } }])
  expect([timesLine(el, 'retry-times'), timesLine(el)]).toEqual(['這個工作', '這次'].map((who) => `${who}的來源之前已經送出 2 次（一批算一次）。`))
  expect(el.querySelector('[role="alert"]')?.textContent).toContain('所以沒有送出')
})

it.each(['RUNNING', 'SUCCEEDED'])('重試 on a job that is %s in another window says so and shows the job as it is now', async (state) => {
  const el = await draw(0, {}, [{ ...stopped, state: 'PARTIAL', reason: 'x', retryable: true, asked_times: 1 }])
  answerPosts({ '/v1/library/jobs/ljob_old/retry': [409, { ok: false, error: 'not_retryable' }] })
  const rest = globalThis.fetch
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => String(input).endsWith('/jobs/ljob_old')
    ? { ok: true, status: 200, json: async () => ({ job: { ...stopped, state, reason: null, retryable: false } }) } : rest(input, init)))
  await click(retryButton(el))
  expect(el.querySelector('[data-testid="v85-reorg-job"]')?.getAttribute('data-state')).toBe(state)
  expect(el.querySelector('[role="alert"]')?.textContent).toBe('這個工作已經在別的視窗接著跑或結束了，所以沒有再重試。畫面已經換成它現在的狀態。')
  expect(retryButton(el)).toBeNull()
})

it('the paragraph rule of the consent card leaves error and note lines their own colour', () => {
  const css = readFileSync(join(__dirname, 'library.css'), 'utf8')
  const selectors = [...css.matchAll(/(?:^|})\s*([^{}]+)\{[^{}]*color:var\(--t2\)[^{}]*\}/g)].flatMap((m) => m[1].split(/,(?=\.v84r)/)).filter((s) => s.includes('.lconsent p'))
  expect(selectors).toEqual(['.v84r .lconsent p:where(:not(.lerr,.why))'])
})
