/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it } from 'vitest'
import i18n from '../../i18n'
import type { Citation } from '../../lib/runtimeApi'
import { CitationMark } from './CitationMark'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let host: HTMLElement
let root: ReturnType<typeof createRoot>

beforeEach(() => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})
afterEach(async () => { await act(async () => root.unmount()); host.remove(); await i18n.changeLanguage('zh-TW') })

const card = async (language: string, over: Partial<Citation>) => {
  await i18n.changeLanguage(language)
  const citation: Citation = { id: '1', title: 'Harbour', snippet: 'Lights on.', source_type: 'SOURCE', label: '來源', ...over }
  await act(async () => { root.render(<MemoryRouter><CitationMark key={JSON.stringify(over)} n="1" citation={citation} /></MemoryRouter>) })
  const mark = host.querySelector<HTMLElement>('.sai-cite__mark')!
  if (mark.getAttribute('aria-expanded') === 'false') await act(async () => { mark.click() })
  return host.querySelector('.sai-cite__panel')!.textContent!
}

it.each([
  ['你儲存的筆記', 'Your saved note'],
  ['模型轉錄', 'Transcribed by a model'],
  ['使用者提供', 'Supplied by you'],
  ['已驗證來源', 'Verified source'],
  ['未驗證來源', 'Unverified source'],
])('the stored label %s is %s in English and stays as it is in Chinese', async (source_label, english) => {
  expect(await card('en', { source_label })).toBe(`Harbour"Lights on."Source: ${english}`)
  expect(await card('zh-TW', { source_label })).toBe(`Harbour「Lights on.」來源：${source_label}`)
})

it('the kind of a passage is in the language of the screen, and a kind without a name is left out', async () => {
  const concept = { source_type: 'CONCEPT', label: '概念', source_label: '你儲存的筆記' }
  expect(await card('en', concept)).toContain('Source: Concept · Your saved note')
  expect(await card('zh-TW', concept)).toContain('來源：概念 · 你儲存的筆記')
  expect(await card('en', { source_type: 'WEB', source_label: '別的說法' })).toContain('Source: Sai Knowledge')
})

it('a video read without its transcript says so in English', async () => {
  const video = { provider: 'YouTube', read_status: 'METADATA_ONLY', snippet: '（只有 YouTube 提供的標題與頻道，沒有逐字稿）', source_label: '未驗證來源' }
  expect(await card('en', video)).not.toMatch(/[\u3000-\u9fff\uff00-\uffef]/)
})
