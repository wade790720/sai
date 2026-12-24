/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { LibraryPage } from '../../sai-home/knowledge/library/model'
import { SourceStatus } from './SourceStatus'

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => { act(() => root?.unmount()); host?.remove() })

function draw(page: Partial<LibraryPage>) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  const region = { id: 'dom_sys', name: '系統' }
  act(() => root!.render(<SourceStatus page={{ id: 'source.ingest.r1', active: true, primary_region: region, ...page } as LibraryPage} onChanged={vi.fn()} />))
  return host
}
const line = (el: HTMLElement) => el.querySelector('[data-testid="v85-auto"]')
const step = (state: string | null, reason: string | null = null) => ({ state, reason, until: null })
const auto = (growth = step('done'), refine = step('done'), organize = step('done')) => ({ growth, refine, organize }) as LibraryPage['auto_growth']

it.each([
  ['being organised', auto(step('pending')), '整理中。', false],
  ['waiting for its region', auto(step('done'), step('done'), step('pending')), '整理中。', false],
  ['over the budget', auto(step('done'), step('pending', 'token_budget')), '還沒整理好。這 30 天的 token 上限用完了。 到設定', true],
  ['done', auto(), '整理好了。', false],
  ['used as it is', auto(step('done'), step('skipped', 'as_is')), '整理好了。原文結構清楚，直接使用原文。', false],
  ['not sent', auto(step(null, 'off'), step(null, 'off'), step(null)), '沒有整理。「讓 Sai 自動整理新資料」沒有開啟，所以內容沒有送出。可以在設定裡開啟。 到設定', true],
])('says in one line that a source is %s', (_name, auto_growth, text, settings) => {
  const el = draw({ auto_growth })
  expect(line(el)?.textContent).toBe(text)
  expect(Boolean(el.querySelector('[data-go="doc:settings"]'))).toBe(settings)
  expect(el.querySelector('[data-testid="v85-activate-open"], [data-testid="v85-auto-retry"]')).toBeNull()
})

it.each([[null, 'Sai 分不出這份屬於哪個區域'], ['new_region', 'Sai 建議為它開一個新區域']])('says why an organised source is in no region (%s)', (reason, text) => {
  const el = draw({ primary_region: null, auto_growth: auto(step('done'), step('done'), step('done', reason)) })
  expect(line(el)?.textContent).toContain(`整理好了。${text}`)
})

it('says that the text looks garbled, whatever the state', () => {
  expect(draw({ text_quality: { low_quality: true } }).querySelector('[data-testid="v85-source-garbled"]')?.textContent).toContain('亂碼')
})
