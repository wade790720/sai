/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import '../../i18n'
import type { ResearchSummary } from '../../lib/runtimeApi'
import { ResearchHistory } from './ResearchPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const run = (id: string, request: string): ResearchSummary =>
  ({ research_run_id: id, state: 'COMPLETED', request, limitations: [], sources: [], claims: [] })
const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as unknown as Response

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  vi.unstubAllGlobals()
})

it('shows the run picked last when an earlier pick answers later', async () => {
  const answer: Record<string, (r: Response) => void> = {}
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/v1/research?')) return Promise.resolve(json({ ok: true, runs: [run('r1', '第一題'), run('r2', '第二題')] }))
    const id = url.split('/v1/research/')[1]
    return new Promise<Response>((resolve) => { answer[id] = resolve })
  }))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<ResearchHistory onClose={() => undefined} />) })
  const rows = [...host.querySelectorAll<HTMLElement>('.sai-research__run')]
  expect(rows.map((r) => r.textContent)).toEqual([expect.stringContaining('第一題'), expect.stringContaining('第二題')])
  await act(async () => { rows[0].click(); rows[1].click() })
  await act(async () => { answer.r2(json({ ok: true, run: run('r2', '第二題') })) })
  await act(async () => { answer.r1(json({ ok: true, run: run('r1', '第一題') })) })
  expect(host.querySelector('.sai-research__request')?.textContent).toBe('第二題')
})

it('drops the error once a run opens again', async () => {
  let up = false
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).includes('/v1/research?')) return json({ ok: true, runs: [run('r1', '第一題')] })
    return up ? json({ ok: true, run: run('r1', '第一題') }) : ({ ok: false, status: 500, json: async () => ({}) }) as unknown as Response
  }))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<ResearchHistory onClose={() => undefined} />) })
  const pick = () => act(async () => { host!.querySelector<HTMLElement>('.sai-research__run')!.click() })
  await pick()
  expect(host.textContent).toContain('無法讀取研究紀錄')
  up = true
  await pick()
  expect(host.querySelector('.sai-research__request')?.textContent).toBe('第一題')
  expect(host.textContent).not.toContain('無法讀取研究紀錄')
})
