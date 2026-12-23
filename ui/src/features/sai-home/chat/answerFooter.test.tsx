/**
 * @vitest-environment happy-dom
 */
import { MotionGlobalConfig } from 'framer-motion'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { AssistantMessage } from '../../home/AssistantMessage'
import { LibrarySourceContext } from '../../home/citationTitle'
import type { StreamMessage } from '../../home/types'
import { PhaseLine } from './ChatView'
import { UsedLine } from './UsedLine'

// happy-dom rejects a cancelled animation as an unhandled error.
MotionGlobalConfig.skipAnimations = true
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock('../../../lib/runtimeApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/runtimeApi')>()),
  runtimeRunOutcome: vi.fn(async () => null),
  runtimeRunHints: vi.fn(async () => []),
  runtimeRunSummary: vi.fn(() => new Promise(() => undefined)),
}))

const TITLES: Record<string, string> = { book: '燈塔精華', pdf: '燈塔手冊', note: '燈塔筆記', other: '港口筆記' }
const cite = (id: string, source_id: string, title: string, over = {}) =>
  ({ id, display_id: id, cite_id: `S${id}`, source_type: 'SOURCE', source_id, object_id: `segment.${id}`, title, document: TITLES[source_id], ...over })
const citations = [
  cite('1', 'book', '第 2 部開篇：燈塔的光，p.129'), cite('2', 'pdf', '燈塔手冊', { page: 7 }), cite('3', 'book', '網頁互動內容 5'),
  cite('4', 'note', '先講結論'), cite('5', 'pdf', '燈塔手冊', { page: 9 }),
]
const metadata = {
  citations,
  source_mix: { total: 3, parts: [{ kind: 'library', count: 3 }] },
  relate: { ran: true, none: false, related: [{ ...citations[0], why: '同一件事' }, { ...cite('9', 'other', '入港'), why: '另一件事' }] },
  portrait_used: { version_id: 'v' },
  model_switches: [{ provider: 'groq', from: 'a', to: 'b', to_provider: 'groq', reason: 'RATE_LIMITED' }],
  growth_receipt: { delta: { concepts_added: 1 }, created: [{ id: 'c', kind: 'CONCEPT', status: 'CANDIDATE', title: '長出的概念' }] },
  cognition: { status: 'FAILED' },
  retrieval: { mode: 'lexical', reason: 'timeout' },
}
const message = { id: 'm', role: 'ASSISTANT', content: '答案 [1][2][3][4][5]', run_id: 'run_1', metadata } as unknown as StreamMessage

let host: HTMLElement
let root: ReturnType<typeof createRoot>
const show = (node: React.ReactNode) => act(async () => {
  root.render(<MemoryRouter><ToastProvider><LibrarySourceContext value={(id) => TITLES[id] ? { title: TITLES[id] } : undefined}>{node}</LibrarySourceContext></ToastProvider></MemoryRouter>)
})
const answer = () => show(<><AssistantMessage message={message} /><UsedLine message={message} /></>)
const times = (word: string) => (host.textContent ?? '').split(word).length - 1

beforeEach(async () => {
  await i18n.changeLanguage('zh-TW')
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); host.remove(); vi.useRealTimers() })

describe('under an answer', () => {
  it('each source stands once, by its own heading, chapter or page, and opens the original', async () => {
    await answer()
    expect([...host.querySelectorAll('.sai-cite-summary li')].map((li) => li.textContent)).toEqual([
      '[1] [3] 燈塔精華 › 第 2 部開篇：燈塔的光，p.129', '[2] [5] 燈塔手冊 › 第 7 頁、第 9 頁', '[4] 燈塔筆記 › 先講結論',
    ])
    expect(host.innerHTML).not.toContain('網頁互動內容')
    expect(times('燈塔精華')).toBe(1)
    expect([...host.querySelectorAll('.sai-cite-summary [data-go]')].map((b) => b.getAttribute('data-go')))
      .toEqual(['src:book?segment.1', 'src:pdf?segment.2', 'src:note?segment.4'])
  })

  it('only the source list, 複製, 有用, 沒用 and 詳細 show until 詳細 opens', async () => {
    await answer()
    expect([...host.querySelectorAll('button')].map((b) => b.textContent).filter((t) => !t?.includes('燈塔'))).toEqual(['複製', '有用', '沒用', '詳細'])
    const extra = ['跟你有關', '回答引用了', '檔案庫 3', 'Sai 認識的你', '改用', '長出的概念', '這一輪只用字面比對']
    for (const word of extra) expect(host.textContent).not.toContain(word)
    await act(async () => { host.querySelector<HTMLElement>('[data-why-toggle]')!.click() })
    for (const word of extra) expect(host.textContent).toContain(word)
    expect(host.textContent).toContain('跟你有關（1）')
    expect(times('燈塔精華')).toBe(1)
  })
})

describe('while the answer is awaited', () => {
  it('the line says in plain words what Sai is doing, and the seconds go on', async () => {
    vi.useFakeTimers({ now: Date.parse('2026-01-01T00:00:05Z') })
    const since = '2026-01-01T00:00:00Z'
    await show(<PhaseLine phase={-1} stage="retrieving" since={since} />)
    expect(host.textContent).toBe('正在檔案庫裡找相關的內容…已經 5 秒')
    await act(async () => { vi.advanceTimersByTime(3000) })
    expect(host.textContent).toContain('已經 8 秒')
    await show(<PhaseLine phase={-1} stage="preparing" found={4} since={since} />)
    expect(host.textContent).toContain('找到 4 段可以參考的內容，正在寫回答…')
    await i18n.changeLanguage('en')
    await show(<PhaseLine phase={-1} stage="preparing" since={since} />)
    expect(host.textContent).toBe('Writing the answer…8 seconds so far')
  })
})
