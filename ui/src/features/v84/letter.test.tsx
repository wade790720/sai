/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../i18n'
import type { DailyLetter } from '../../lib/runtimeApi'
import { renderLetter } from './letter'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })

const base: DailyLetter = {
  date: '2026-11-08', since: '2026-11-07T01:00:00+00:00', total: 0, counts: {}, status: 'empty',
  paragraphs: [], insight: null, questions: [], evidence: {},
}
const written: DailyLetter = {
  ...base, status: 'written', total: 2, counts: { source_imported: 1, summary_revised: 2 },
  paragraphs: [[{ text: '讀了一份 <筆記>。', refs: ['chg_1'] }, { text: '你記下了偏好。', refs: ['pc_1'] }]],
  insight: { text: '你在意測試。', refs: ['pc_1'] },
  questions: [{ text: '這份筆記屬於哪個主題？', refs: ['chg_1'] }],
  evidence: {
    chg_1: { kind: 'change', label: 'Imported notes.md', at: '2026-11-08T01:00:00+00:00', change_kind: 'source_imported' },
    pc_1: { kind: 'context', label: '測試優先', category: 'PREFERENCE' },
  },
}

let librarySources: unknown[] = []

function stub(letter: DailyLetter | 'down') {
  librarySources = []
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    calls.push(url)
    if (url.includes('/v1/letter/today')) return letter === 'down' ? { ok: false, status: 500, json: async () => ({}), text: async () => '' } : json({ ok: true, letter })
    if (url.includes('/v1/universe')) return json({ ok: true, candidates: [], totals: {}, growth_enabled: false })
    if (url.endsWith('/v1/library')) return json({ groups: [] })
    if (url.includes('/v1/library/sources')) return json({ sources: librarySources })
    if (url.includes('/v1/providers')) return json({ providers: [] })
    if (url.includes('/v1/conversations')) return json({ threads: [] })
    return json({})
  }))
  return calls
}

async function open() {
  const { SaiWorkspace } = await import('./SaiWorkspace')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter><SaiWorkspace /></MemoryRouter>) })
  await act(async () => { await new Promise((r) => setTimeout(r, 80)) })
  return { host, close: async () => { await act(async () => { root.unmount() }); host.remove() } }
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
  location.hash = ''
})

describe('renderLetter', () => {
  it('counts only what the change log counted and omits zero chips', () => {
    const { props } = renderLetter(written)
    expect(props).toContain('讀了 1 份新來源')
    expect(props).toContain('改了 2 個理解')
    expect(props).toContain('1 個問題')
    expect(props).not.toContain('合併')
  })

  it('shows contradictions and finished background jobs when the stores counted some', () => {
    const { props } = renderLetter({ ...written, contradictions: 2, background_jobs: 3 })
    expect(props).toContain('2 個矛盾')
    expect(props).toContain('完成了 3 件背景工作')
    const none = renderLetter({ ...written, contradictions: 0, background_jobs: null }).props
    expect(none).not.toContain('矛盾')
    expect(none).not.toContain('背景工作')
  })

  it('does not say nothing changed when a store counted something, and gives one next step', () => {
    const { props, html } = renderLetter({ ...base, contradictions: 1 })
    expect(props).toContain('1 個矛盾')
    expect(html).not.toContain('沒有新的變化')
    expect(html).toContain('看矛盾的兩邊')
    const jobsOnly = renderLetter({ ...base, background_jobs: 2 }).html
    expect(jobsOnly).toContain('匯入一份來源')
    expect(jobsOnly).not.toContain('看矛盾的兩邊')
  })

  it('an answered question stops counting and offers no second answer', () => {
    const { props, html } = renderLetter({ ...written, questions: [{ ...written.questions[0], context_id: 'ctx_1' }] })
    expect(props).not.toContain('個問題')
    expect(html).toContain('ask done')
    expect(html).toContain('已記成候選')
    expect(html).not.toContain('data-letter-answer')
    expect(html).not.toContain('想問你')
  })

  it('puts a saved draft back in its own box, escaped', () => {
    const { html } = renderLetter({ ...written, questions: [written.questions[0], { text: '第二題？', refs: ['chg_1'] }] }, new Map([[1, 'a<b']]))
    expect(html).toContain('data-letter-draft="0"></textarea>')
    expect(html).toContain('data-letter-draft="1">a&lt;b</textarea>')
  })

  it('a question after a hidden one keeps its place in the stored letter', () => {
    const { html } = renderLetter({ ...written, questions: [{ text: '第二題？', refs: ['chg_1'], index: 1 }] }, new Map([[1, '草稿']]))
    expect(html).toContain('data-letter-draft="1">草稿</textarea>')
    expect(html).toContain('data-letter-answer="1"')
  })

  it('escapes the model text', () => {
    const { html } = renderLetter(written)
    expect(html).toContain('讀了一份 &lt;筆記&gt;。')
    expect(html).not.toContain('<筆記>')
  })

  it('keeps the empty state to one sentence and one next step, with no second import link', () => {
    const { props, html } = renderLetter(base)
    expect(props).toBe('')
    expect(html).toContain('上次的信之後，沒有新的變化。')
    expect(html).toContain('匯入一份來源，明天的信就會有內容。')
    expect(renderLetter({ ...base, since: '' }).html).toContain('Sai 還沒有記到任何變化。')
  })

  it('shows the numbers and 「信還沒寫好」 when the model failed', () => {
    const { props, html } = renderLetter({ ...base, status: 'failed', counts: { source_imported: 3 } })
    expect(props).toContain('讀了 3 份新來源')
    expect(html).toContain('信還沒寫好。')
    expect(html).toContain('data-letter-retry')
  })
})

describe('今天 letter on the page', () => {
  it('opens the basis of a sentence on click and closes it on a second click', async () => {
    vi.stubEnv('DEV', false)
    stub(written)
    const { host, close } = await open()
    const sentence = host.querySelector<HTMLElement>('#v84r-letter .v84r-lsent')
    expect(sentence?.textContent).toBe('讀了一份 <筆記>。')
    const basis = sentence!.closest('.para')!.nextElementSibling as HTMLElement
    expect(basis.hidden).toBe(true)
    await act(async () => { sentence!.click() })
    expect(basis.hidden).toBe(false)
    expect(basis.textContent).toContain('Imported notes.md')
    await act(async () => { sentence!.click() })
    expect(basis.hidden).toBe(true)
    expect(host.querySelector('#v84r-lprops')?.textContent).toContain('讀了 1 份新來源')
    expect(host.querySelector('#doc')?.textContent).not.toContain('還沒有紀錄')
    expect(host.querySelectorAll('#doc .para')).toHaveLength(1)
    expect(host.querySelector('[data-letter-ask]')).toBeNull()
    await close()
  }, 30_000)

  it('swaps the basis when another sentence of the paragraph is clicked and closes it only on the same one', async () => {
    vi.stubEnv('DEV', false)
    stub(written)
    const { host, close } = await open()
    const [a, b] = Array.from(host.querySelectorAll<HTMLElement>('#v84r-letter .para .v84r-lsent'))
    const basis = a.closest('.para')!.nextElementSibling as HTMLElement
    await act(async () => { a.click() })
    await act(async () => { b.click() })
    expect(basis.hidden).toBe(false)
    expect(basis.textContent).toContain('測試優先')
    await act(async () => { b.click() })
    expect(basis.hidden).toBe(true)
    await close()
  }, 30_000)

  it('shows the empty state and no demo text when nothing changed', async () => {
    vi.stubEnv('DEV', false)
    stub(base)
    const { host, close } = await open()
    const doc = host.querySelector('#doc')!
    expect(doc.textContent).toContain('上次的信之後，沒有新的變化。')
    for (const demo of ['讀了 3 份', 'SPEC.yaml', '半馬', '我注意到']) expect(doc.textContent).not.toContain(demo)
    await close()
  }, 30_000)

  it('says the read failed when the runtime is down', async () => {
    vi.stubEnv('DEV', false)
    const calls = stub('down')
    const { host, close } = await open()
    expect(host.querySelector('#v84r-letter')?.textContent).toContain('讀取失敗')
    const before = calls.filter((url) => url.includes('/v1/letter/today')).length
    await act(async () => { host.querySelector<HTMLElement>('[data-letter-retry]')!.click() })
    const reads = calls.filter((url) => url.includes('/v1/letter/today'))
    expect(reads.length).toBe(before + 1)
    expect(reads.at(-1), 'a failed read is read again, not written again').not.toContain('retry=1')
    await close()
  }, 30_000)

  it('saves an answer as a candidate and shows the question answered', async () => {
    vi.stubEnv('DEV', false)
    const calls = stub(written)
    const posts: string[] = []
    const inner = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes('/v1/letter/answer')) {
        posts.push(String(init?.body))
        return json({ ok: true, letter: { ...written, questions: [{ ...written.questions[0], context_id: 'ctx_1' }] } })
      }
      return inner(input, init)
    }))
    const { host, close } = await open()
    const button = () => host.querySelector<HTMLButtonElement>('[data-letter-answer]')
    await act(async () => { button()!.click() })
    expect(posts).toEqual([])
    expect(host.querySelector('.v84r-lnote')?.textContent).toBe('先寫下你的回答。')
    host.querySelector('textarea')!.value = '放在跑步主題'
    await act(async () => { button()!.click() })
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(JSON.parse(posts[0])).toEqual({ date: '2026-11-08', index: 0, text: '放在跑步主題' })
    expect(button()).toBeNull()
    expect(host.querySelector('#v84r-letter .ask.done')?.textContent).toContain('已記成候選')
    expect(calls.filter((u) => u.includes('/v1/letter/today'))).toHaveLength(1)
    await close()
  }, 30_000)

  it('keeps the draft and says so when the answer is not saved', async () => {
    vi.stubEnv('DEV', false)
    stub(written)
    const inner = globalThis.fetch
    const refused = { ok: false, status: 500, json: async () => ({}), text: async () => '' }
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<unknown> => (
      String(input).includes('/v1/letter/answer') ? refused : inner(input, init))))
    const { host, close } = await open()
    host.querySelector('textarea')!.value = '放在跑步主題'
    await act(async () => { host.querySelector<HTMLButtonElement>('[data-letter-answer]')!.click() })
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(host.querySelector('.v84r-lnote')?.textContent).toBe('沒有記下來。請再試一次。')
    expect(host.querySelector('textarea')!.value).toBe('放在跑步主題')
    expect(host.querySelector<HTMLButtonElement>('[data-letter-answer]')!.disabled).toBe(false)
    await close()
  }, 30_000)

  const twoAsks: DailyLetter = { ...written, questions: [written.questions[0], { text: '第二題？', refs: ['chg_1'] }] }
  const typeInto = (box: HTMLTextAreaElement, text: string) => {
    box.value = text
    box.dispatchEvent(new Event('input', { bubbles: true }))
  }

  it('saving one answer keeps what is typed in the other box', async () => {
    vi.stubEnv('DEV', false)
    stub(twoAsks)
    const inner = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<unknown> => (
      String(input).includes('/v1/letter/answer')
        ? json({ ok: true, letter: { ...twoAsks, questions: [{ ...twoAsks.questions[0], context_id: 'ctx_1' }, twoAsks.questions[1]] } })
        : inner(input, init))))
    const { host, close } = await open()
    const [first, second] = Array.from(host.querySelectorAll<HTMLTextAreaElement>('#v84r-letter textarea'))
    typeInto(first, '第一個回答')
    typeInto(second, '還沒寫完 <的第二題')
    await act(async () => { host.querySelector<HTMLButtonElement>('[data-letter-answer="0"]')!.click() })
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(host.querySelector('#v84r-letter .ask.done')).not.toBeNull()
    const left = host.querySelectorAll<HTMLTextAreaElement>('#v84r-letter textarea')
    expect(left).toHaveLength(1)
    expect(left[0].value).toBe('還沒寫完 <的第二題')
    await close()
  }, 30_000)

  it('keeps what is typed when the frame is rebuilt', async () => {
    stub(twoAsks)
    const { host, close } = await open()
    typeInto(host.querySelectorAll<HTMLTextAreaElement>('#v84r-letter textarea')[1], '第二題的草稿')
    const frame = host.querySelector('#v84r-letter')
    librarySources = [{ id: 'source.ingest.a', title: 'a', source_kind: null, imported_at: null, active: true, citation_count: 0, refined: { id: 'rf_1', stale: false } }]
    await act(async () => { window.dispatchEvent(new Event('sai:library')) })
    await act(async () => { await new Promise((r) => setTimeout(r, 80)) })
    expect(host.querySelector('#v84r-letter')).not.toBe(frame)
    const boxes = host.querySelectorAll<HTMLTextAreaElement>('#v84r-letter textarea')
    expect(Array.from(boxes, (b) => b.value)).toEqual(['', '第二題的草稿'])
    await close()
  }, 30_000)

  it('announces why an answer was not saved from a live region that is already there', async () => {
    vi.stubEnv('DEV', false)
    stub(written)
    const { host, close } = await open()
    const note = host.querySelector<HTMLElement>('#v84r-letter [role="status"]')!
    expect(note.hidden).toBe(false)
    expect(note.textContent).toBe('')
    await act(async () => { host.querySelector<HTMLButtonElement>('[data-letter-answer]')!.click() })
    expect(host.querySelector('#v84r-letter [role="status"]')).toBe(note)
    expect(note.textContent).toBe('先寫下你的回答。')
    await close()
  }, 30_000)

  it('retry asks the server again with retry=1', async () => {
    vi.stubEnv('DEV', false)
    const calls = stub({ ...base, status: 'failed', counts: { source_imported: 1 } })
    const { host, close } = await open()
    await act(async () => { host.querySelector<HTMLElement>('[data-letter-retry]')!.click() })
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(calls.filter((u) => u.includes('/v1/letter/today'))).toHaveLength(2)
    expect(calls.some((u) => u.includes('retry=1'))).toBe(true)
    await close()
  }, 30_000)
})
