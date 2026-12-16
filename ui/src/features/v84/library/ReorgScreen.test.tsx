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

async function draw(resend: number | undefined) {
  await setAppLocale('zh-TW')
  const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('/v1/library/reorganize/preview')
    ? json({ ok: true, purpose: 'library_reorg', provider: 'qwen', chain: ['qwen-a'], source_ids: ['a'], count: 1, head_chars: 300, scope: 's', batch_size: 8, batches: 1, retries_per_batch: 2, max_calls: 3, resend_batches: resend })
    : json({ ok: true, jobs: [] })))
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
