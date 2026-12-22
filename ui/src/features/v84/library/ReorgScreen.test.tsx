/**
 * @vitest-environment happy-dom
 */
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
  expect(box?.textContent).toContain('下一次按整理時接著跑')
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
  expect(text).toBe('有 2 份來源沒有取得建議。它們留在這個工作裡，下一次按整理不送它們，只送下方同意卡片上的其他來源。那些來源都有建議之後，再按一次整理，這個工作就接著跑。')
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
