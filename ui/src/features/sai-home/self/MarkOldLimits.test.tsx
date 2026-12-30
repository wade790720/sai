/**
 * @vitest-environment happy-dom
 */
import { act as step, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { LimitMarks, LimitMarksJob, LimitMarksPreview } from '../../../lib/runtimeApi'
import type { Act } from './changes'
import { MarkOldLimits } from './MarkOldLimits'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const PREVIEW: LimitMarksPreview = {
  ok: true, error: null, purpose: 'personal_limit_marks', provider: 'codex_subscription', egress_host: 'chatgpt.com', local: false,
  models: ['gpt-x'], entries: 3, calls: 1, tokens_est: 4200, scope: 's1',
}
const JOB: LimitMarksJob = { id: 'run1', state: 'running', done: 0, total: 1, error: null, answered: 0, limits: 0, elapsed_s: 0 }
const EMPTY: LimitMarks = { preview: { ...PREVIEW, ok: false, error: 'nothing_to_mark', entries: 0, calls: 0 }, to_confirm: [], job: null }

function runtime(server: { state: LimitMarks; job: LimitMarksJob; refuse?: { status: number; error: string } }) {
  const sent: { method: string; path: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '')
    const reply = (status: number, body: unknown) => ({ ok: status < 300, status, json: async () => body })
    if (init?.method && init.method !== 'GET') {
      sent.push({ method: init.method, path, body: JSON.parse(String(init.body)) })
      if (server.refuse) return reply(server.refuse.status, { ok: false, error: server.refuse.error })
      return reply(200, { ok: true, job: server.job, item: {} })
    }
    return path.endsWith('/limit-marks') ? reply(200, { ok: true, ...server.state }) : reply(200, { ok: true, job: server.job })
  }))
  return sent
}

let root: Root | null = null
const settle = (ms = 0) => step(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, i ? 0 : ms)) })

function Page() {
  const [reads, setReads] = useState(0)
  const act: Act = async (run) => { try { await run(); return true } catch { return false } finally { setReads((n) => n + 1) } }
  return <MarkOldLimits act={act} changed={reads} />
}
async function draw() {
  const host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  await step(async () => { root?.render(<Page />) })
  await settle()
}
const button = (name: string) => [...document.querySelectorAll('button')].find((b) => b.textContent?.trim() === name)
const press = async (name: string) => { await step(async () => { button(name)?.click() }); await settle() }
afterEach(async () => {
  await step(async () => root?.unmount())
  root = null
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('找出身體的限制', () => {
  it('shows nothing when no entry waits', async () => {
    runtime({ state: EMPTY, job: JOB })
    await draw()
    expect(document.querySelector('button')).toBeNull()
  })

  it('says how many entries go, to which service, and that the text leaves this computer, and sends nothing before the person agrees', async () => {
    const server = { state: { ...EMPTY, preview: PREVIEW }, job: JOB }
    const sent = runtime(server)
    await draw()
    await press('找出身體的限制')
    const text = document.querySelector('[role="dialog"]')?.textContent ?? ''
    for (const said of ['要送出這台電腦', '3 筆', 'ChatGPT 訂閱（chatgpt.com）', '最多呼叫 1 次']) expect(text).toContain(said)
    expect(button('送出並標記')?.disabled).toBe(true)
    await press('送出並標記')
    expect(sent).toEqual([])

    await step(async () => { document.querySelector<HTMLInputElement>('[role="dialog"] input[type="checkbox"]')?.click() })
    await press('送出並標記')
    const { purpose, provider, egress_host, models, scope } = PREVIEW
    expect(sent).toEqual([{ method: 'POST', path: '/v1/context/limit-marks', body: { consent: { purpose, provider, egress_host, models, scope } } }])

    server.state = { ...EMPTY, to_confirm: [{ id: 'ctx_a', title: '堅果', content: '吃到堅果喉嚨會腫起來' }, { id: 'ctx_b', title: '辣', content: '不愛吃辣' }] }
    server.job = { ...JOB, state: 'done', done: 1, answered: 3, limits: 2 }
    await settle(1100)
    expect(document.body.textContent).toContain('看完 3 筆，其中 2 筆標成身體的限制。')
    const spicy = [...document.querySelectorAll('label')].find((l) => l.textContent?.includes('不愛吃辣'))
    const dialog = () => document.querySelector('[role="dialog"]')?.textContent ?? ''
    expect(dialog()).toContain('回答要顧到這些嗎？')
    expect(dialog()).toContain('家人和客人的限制也算，請保持勾選。')
    expect(dialog()).not.toContain('可能不再顧到這一筆')
    await step(async () => { spicy?.querySelector('input')?.click() })
    expect(spicy?.closest('li')?.textContent).toContain('之後的回答可能不再顧到這一筆')
    sent.length = 0
    await press('存下答案')
    expect(sent).toEqual([
      { method: 'PATCH', path: '/v1/context/ctx_a', body: { body_limit: true } },
      { method: 'PATCH', path: '/v1/context/ctx_b', body: { body_limit: null } },
    ])
  })

  it('leaves an entry alone that another window answered while this one was open', async () => {
    const server = { state: { ...EMPTY, to_confirm: [{ id: 'ctx_a', title: '', content: '甲' }, { id: 'ctx_b', title: '', content: '乙' }] }, job: JOB }
    const sent = runtime(server)
    await draw()
    await press('確認身體的限制（2）')
    server.state = { ...EMPTY, to_confirm: [{ id: 'ctx_b', title: '', content: '乙' }] }
    await press('存下答案')
    expect(sent.map((s) => s.path)).toEqual(['/v1/context/ctx_b'])
  })

  it('says that nothing changed when the run fails, and offers it again', async () => {
    const server: { state: LimitMarks; job: LimitMarksJob } = { state: { ...EMPTY, preview: PREVIEW, job: JOB }, job: { ...JOB, state: 'failed', error: 'no_answer' } }
    runtime(server)
    await draw()
    await press('找出身體的限制')
    expect(document.body.textContent).toContain('第 1／1 次')
    server.state = { ...EMPTY, preview: PREVIEW }
    await settle(1100)
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('沒有改動任何條目')
    expect(button('送出並標記')).toBeDefined()
  })

  it('shows the new preview and asks again when the consent no longer matches', async () => {
    const server = { state: { ...EMPTY, preview: PREVIEW }, job: JOB, refuse: { status: 409, error: 'consent_mismatch' } }
    runtime(server)
    await draw()
    await press('找出身體的限制')
    await step(async () => { document.querySelector<HTMLInputElement>('[role="dialog"] input[type="checkbox"]')?.click() })
    server.state = { ...EMPTY, preview: { ...PREVIEW, entries: 4 } }
    await press('送出並標記')
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('沒有送出')
    expect(document.body.textContent).toContain('4 筆條目還沒有標記')
    expect(button('送出並標記')?.disabled).toBe(true)
  })
})
