/**
 * @vitest-environment happy-dom
 */
import { act, type ReactElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { GrowthReceipt } from '../features/home/GrowthReceipt'
import { WhyPanel } from '../features/home/WhyPanel'
import { Handbook } from '../features/v84/library/Handbook'
import type { LibraryContext } from '../features/v84/library/LibraryScreens'
import { RefinedScreen } from '../features/v84/library/RefinedScreen'
import { SourceScreen } from '../features/v84/library/SourceScreen'
import { setAppLocale } from '../i18n'
import type { GrowthReceipt as Receipt } from './runtimeApi'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const by = { provider: 'local_openai_compatible', model: 'qwen2.5:7b' }
const ctx = { lib: { sources: [], tree: { regions: [] }, source: () => undefined, notePage: () => undefined }, atlas: new Set() } as unknown as LibraryContext
const page = {
  id: 'a', title: '標籤', source_kind: 'IMAGE', summary: '', original: { uri: null, location: 'LOCAL_FILE', file: true, markdown: false },
  concepts: [], candidates: [], citation_count: 0, cited_by: [], primary_region: null, also_in: [], source_folder: '', active: true,
  imported_at: '2026-11-05T00:00:00Z', aliases: [], unread_chars: 0, revisions: [],
}
const book = {
  id: 'hb_1', version: 1, status: 'COMPLETE', at: '2026-12-20T08:00:00Z', reasons: [], stale_reason: null, passages: [], sources: [],
  not_used: [], questions: [], answers: [], replies: [], quote_check: { total: 0, verbatim: 0 },
}
const receipt = { delta: { concepts_added: 1 }, created: [] } as unknown as Receipt

/** Each line that only names the model: the screen, what the runtime answers it, and where the line is. */
const LINES: Record<string, (local?: boolean) => { screen: ReactElement; answers: Record<string, unknown>; line: string }> = {
  'under an answer': (local) => ({
    screen: <WhyPanel runId="r1" />, line: '.sai-why__trace',
    answers: { '/v1/runs/r1/summary': { summary: { final_provider: by.provider, final_model: by.model, final_local: local } } },
  }),
  'the receipt of new concepts': (local) => ({
    screen: <GrowthReceipt receipt={{ ...receipt, ...by, local }} />, line: '[data-testid="growth-model"]', answers: {},
  }),
  'a refined document': (local) => ({
    screen: <RefinedScreen refinedId="ref_1" />, line: '[data-testid="v85-refined-meta"]',
    answers: { '/v1/library/refined/ref_1': { refined: { id: 'ref_1', ...by, local } } },
  }),
  'the long 跨書整理': (local) => ({
    screen: <Handbook regionId="dom_a" ctx={ctx} onMade={() => undefined} />, line: '[data-testid="v85-handbook-meta"]',
    answers: { '/v1/library/handbook': { preview: { ok: false, error: 'no_model', count: 2, min: 2, max: 10 }, standing: null, newer_partial: null, job: null, handbook: { ...book, provider: by.provider, models: [by.model], local } } },
  }),
  'the text read from an image': (local) => ({
    screen: <SourceScreen sourceKey="a" ctx={ctx} />, line: '[data-testid="v85-source-ocr"]',
    answers: { '/v1/library/sources/a': { source: { ...page, ocr: { ...by, local, egress_host: null, description: '', uncertain: '', text: '總額', pages: [] } } } },
  }),
}

let unmount = () => undefined as void
beforeEach(() => setAppLocale('zh-TW'))
afterEach(() => { unmount(); vi.unstubAllGlobals() })

it.each(Object.keys(LINES).flatMap((where) => [true, false, undefined].map((local) => [where, local] as const)))(
  '%s says 本機 only when the runtime does: local %s', async (where, local) => {
    const { screen, answers, line } = LINES[where](local)
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const body = answers[new URL(String(input), 'http://sai.test').pathname]
      return { ok: !!body, status: body ? 200 : 404, headers: new Headers(), json: async () => body ?? { ok: false, error: 'not_found' } }
    }))
    const host = document.body.appendChild(document.createElement('div'))
    const root = createRoot(host)
    unmount = () => { act(() => root.unmount()); host.remove() }
    await act(async () => { root.render(screen); await new Promise((r) => setTimeout(r, 20)) })
    const text = host.querySelector(line)?.textContent
    expect(text).toContain('qwen2.5:7b')
    expect(text?.includes('（本機）')).toBe(local === true)
  })
