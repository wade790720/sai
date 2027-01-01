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
const step = (state: string | null, reason: string | null = null, parts?: { read: number; total: number }) => ({ state, reason, until: null, parts })
const auto = (growth = step('done'), refine = step('done'), organize = step('done')) => ({ growth, refine, organize }) as LibraryPage['auto_growth']

it.each([
  ['being organised', auto(step('pending')), '整理中。', false],
  ['waiting for its region', auto(step('done'), step('done'), step('pending')), '整理中。', false],
  ['over the budget', auto(step('done'), step('pending', 'token_budget')), '還沒整理好。這 30 天的 token 上限用完了。 到設定', true],
  ['done', auto(), '整理好了。', false],
  ['used as it is', auto(step('done'), step('skipped', 'as_is')), '整理好了。這份只留原文。', false],
  ['not sent', auto(step(null, 'off'), step(null, 'off'), step(null)), '沒有整理。「讓 Sai 自動整理新資料」沒有開啟，所以內容沒有送出。可以在設定裡開啟。 到設定', true],
])('says in one line that a source is %s', (_name, auto_growth, text, settings) => {
  const el = draw({ auto_growth })
  expect(line(el)?.textContent).toBe(text)
  expect(Boolean(el.querySelector('[data-go="doc:settings"]'))).toBe(settings)
  expect(el.querySelector('[data-testid="v85-activate-open"], [data-testid="v85-auto-retry"]')).toBeNull()
})

it.each([
  ['to the end', auto(step('done', null, { read: 12, total: 12 })), '整理好了。讀了 12 段，共 12 段。', 'done'],
  ['up to a part whose answer could not be used', auto(step('failed', 'unusable_answer', { read: 11, total: 12 })), '整理沒有完成。模型的回答不能用。讀了 11 段，共 12 段。', 'stuck'],
  ['up to the token limit', auto(step('pending', 'token_budget', { read: 3, total: 12 })), '還沒整理好。這 30 天的 token 上限用完了。讀了 3 段，共 12 段。 到設定', 'waiting'],
  ['only at its start, by the old rule', auto(step('done', 'start_only')), '整理好了。這份比較長，Sai 之前只讀了開頭的 12,000 字。要讀到最後，請到設定把自動整理關掉再開啟，選「也處理現有的來源」。 到設定', 'done'],
])('says how far a long source was read: %s', (_name, auto_growth, text, state) => {
  const el = draw({ auto_growth })
  expect(line(el)?.textContent).toBe(text)
  expect(line(el)?.getAttribute('data-state')).toBe(state)
  expect(Boolean(el.querySelector('[data-testid="v85-auto-retry"]'))).toBe(state === 'stuck')
})

it.each([[null, 'Sai 分不出這份屬於哪個區域'], ['new_region', 'Sai 建議為它開一個新區域']])('says why an organised source is in no region (%s)', (reason, text) => {
  const el = draw({ primary_region: null, auto_growth: auto(step('done'), step('done'), step('done', reason)) })
  expect(line(el)?.textContent).toContain(`整理好了。${text}`)
})

it('says that the text looks garbled, whatever the state', () => {
  expect(draw({ text_quality: { low_quality: true } }).querySelector('[data-testid="v85-source-garbled"]')?.textContent).toContain('亂碼')
})

it('leads from an older version that is off to the newest one, with no button that would seem to do nothing', () => {
  const el = draw({ active: false, off: true, newer: 'source.ingest.r2' })
  expect(el.textContent).toBe('這是舊版本，Sai 不會使用它。 打開最新版本')
  expect(el.querySelector('[data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.r2')
  expect(el.querySelector('button[data-testid="v85-activate-open"]')).toBeNull()
})

it('also offers 重新啟用 on an older version that came back under a path of its own', () => {
  const el = draw({ active: false, off: true, newer: 'source.ingest.r2', beside: true })
  expect(el.querySelector('[data-testid="v85-source-older"]')?.textContent).toBe('這是舊版本，Sai 不會使用它。 打開最新版本')
  expect(el.querySelector('button[data-testid="v85-activate-open"]')?.textContent).toBe('重新啟用')
})

it('says that the content is personal, with no 重新啟用 that would fail', () => {
  const el = draw({ active: false, personal: true })
  expect(el.textContent).toBe('你把這份檔案的內容標為個人，所以 Sai 沒有使用它。')
  expect(el.querySelector('button')).toBeNull()
})

it('names the file with the same text that 停用 left in use, and links to it', () => {
  const same_text = [{ id: 'source.ingest.r2', title: '課本', imported_at: '2027-01-01T10:00:00+08:00' }]
  const el = draw({ active: false, off: true, same_text }).querySelector('[data-testid="v85-source-same-text"]')
  expect(el?.textContent).toBe('另有檔案的文字和它相同，仍在使用：課本（2027年1月1日 匯入）')
  expect(el?.querySelector('a, button')?.getAttribute('data-go')).toBe('src:source.ingest.r2')
  expect(draw({ active: false, off: true, same_text: [] }).querySelector('[data-testid="v85-source-same-text"]')).toBeNull()
})
