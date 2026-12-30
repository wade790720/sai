/**
 * @vitest-environment happy-dom
 */
import { MotionGlobalConfig } from 'framer-motion'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import i18n from '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { runtimeRunSummary } from '../../../lib/runtimeApi'
import { LibrarySourceContext } from '../../home/citationTitle'
import type { StreamMessage } from '../../home/types'
import { UsedLine } from './UsedLine'

// happy-dom rejects a cancelled animation as an unhandled error.
MotionGlobalConfig.skipAnimations = true
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const used = (source_id: string | null, object_id: string) => ({ bundle_id: 'bundle.x', source_id, object_id })
vi.mock('../../../lib/runtimeApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/runtimeApi')>()),
  runtimeRunOutcome: vi.fn(async () => null),
  runtimeRunHints: vi.fn(async () => []),
  runtimeRunSummary: vi.fn(async () => ({
    history_integrity: { status: 'COMPLETE' }, final_provider: 'groq', final_model: 'm',
    personal_context_used: ['ctx_1', 'ctx_2'], personal_context_categories: ['GOAL', 'GOAL'],
    knowledge_used: [
      used('source.ingest.a', 'segment.1'), used('source.ingest.a', 'segment.2'),
      used('source.ingest.gone', 'segment.3'), used(null, 'concept.4'),
    ],
  })),
}))

const web = (url: string, host: string, status = 'READ') => ({ url, final_url: url, host, status, kind: 'web' })
const metadata = {
  citations: [{ id: '1', cite_id: 'S1', title: '海事局', source_type: 'SOURCE', source_id: 'web:1', url: 'https://sea.example/a', provider: 'Web' }],
  read_sources: [web('https://sea.example/a', 'sea.example'), web('https://port.example/b', 'port.example')],
  relate: { ran: true, none: false, related: [{
    id: '2', cite_id: 'S2', title: '甲', source_type: 'SOURCE', source_id: 'source.ingest.a', provider: 'OTHER', label: '來源', source_label: '你儲存的筆記', why: '同一件事',
  }] },
}
const message = (over = {}) => ({ id: 'm', role: 'ASSISTANT', content: '答案 [1]', run_id: 'run_1', metadata: { ...metadata, ...over } }) as unknown as StreamMessage

let host: HTMLElement
let root: ReturnType<typeof createRoot>
const open = async (m = message()) => {
  await act(async () => {
    root.render(
      <MemoryRouter><ToastProvider><LibrarySourceContext value={(id) => ['source.ingest.a', 'source.ingest.twin'].includes(id) ? { title: '燈塔精華' } : undefined}>
        <UsedLine message={m} />
      </LibrarySourceContext></ToastProvider></MemoryRouter>)
  })
  await act(async () => { host.querySelector<HTMLElement>('[data-why-toggle]')!.click() })
}

beforeEach(async () => {
  await i18n.changeLanguage('zh-TW')
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); host.remove() })

it('the steps name sources and kinds of context, never an id or a code', async () => {
  await open()
  const rows = () => [...host.querySelectorAll('.sai-why__item')].map((li) => li.textContent)
  expect(rows()).toEqual(['目標2 項', '燈塔精華2 段', '查不到名稱的內容2 段'])
  expect(host.textContent).not.toMatch(/source\.|segment\.|concept\.|ctx_|COMPLETE|goal/)
  await act(async () => { await i18n.changeLanguage('en') })
  expect(rows()).toEqual(['Goals2 items', '燈塔精華2 passages', 'Material with no known name2 passages'])
})

it('two sources with one title are two rows in the steps', async () => {
  vi.mocked(runtimeRunSummary).mockResolvedValueOnce({
    history_integrity: { status: 'COMPLETE' },
    knowledge_used: [used('source.ingest.a', 'segment.1'), used('source.ingest.twin', 'segment.1'), used('source.ingest.a', 'segment.2')],
  })
  await open()
  expect([...host.querySelectorAll('.sai-why__item')].map((li) => li.textContent)).toEqual(['燈塔精華2 段', '燈塔精華1 段'])
})

it('a page that is in the source list is counted as read but not listed a second time', async () => {
  await open()
  expect(host.textContent).toContain('讀了 2 個網頁')
  expect(host.textContent).toContain('port.example')
  expect(host.textContent).not.toContain('sea.example')
})

it('no empty list stands under the count when every page is in the source list', async () => {
  await open(message({ read_sources: metadata.read_sources.slice(0, 1) }))
  expect(host.textContent).toContain('讀了 1 個網頁')
  expect([...host.querySelectorAll('.sn-chat-used-list')].filter((ul) => !ul.children.length)).toEqual([])
})

it.each([
  ['zh-TW', '沒有連線，因為 Sai 讀不到這台電腦設定的憑證檔'],
  ['en', 'not opened, because Sai cannot read the certificate file set on this computer'],
])('a link that was not opened because of the certificate file says so in %s', async (locale, cause) => {
  await i18n.changeLanguage(locale)
  await open(message({ read_sources: [{ ...web('https://youtu.be/a', 'youtube.com', 'FAILED'), failure_code: 'CERTIFICATE_FILE' }] }))
  expect(host.querySelector('.is-failed')!.textContent).toBe(`youtube.com · ${cause}`)
})

it('a card in 詳細 has no code for the kind of source, and Escape closes only the card', async () => {
  await open()
  const mark = host.querySelector<HTMLElement>('.sai-cite__mark')!
  const escape = () => act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  await act(async () => { mark.click() })
  expect(host.querySelector('.sai-cite__meta')!.textContent).toBe('來源：你儲存的筆記')
  await escape()
  expect(host.querySelector('.sai-cite__panel')).toBeNull()
  expect(host.querySelector('[data-testid="answer-detail"]')).not.toBeNull()
  expect(document.activeElement).toBe(mark)
  await escape()
  expect(host.querySelector('[data-testid="answer-detail"]')).toBeNull()
})

it('the steps name each item about the person that the answer used, and its kind once the item is gone', async () => {
  vi.mocked(runtimeRunSummary).mockResolvedValueOnce({
    history_integrity: { status: 'COMPLETE' }, knowledge_used: [],
    personal_context_used: ['ctx_1', 'ctx_2', 'ctx_3', 'ctx_4'],
    personal_context_categories: ['CONSTRAINT', 'CONSTRAINT', 'GOAL', 'GOAL'],
    personal_context_titles: ['對花生過敏', null, '年底跑完半馬', null],
  })
  await open()
  const rows = [...host.querySelectorAll('.sai-why__item')].map((li) => li.textContent)
  expect(rows).toEqual(['對花生過敏限制', '年底跑完半馬目標', '限制1 項', '目標1 項'])
})
