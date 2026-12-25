/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../../i18n'
import { ToastProvider } from '../../../components/Toast'
import { FirstRun } from './FirstRun'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: unknown; headers: Record<string, string> }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

const inventoried = { id: 'col_1', name: '', status: 'INVENTORIED', file_count: 3, items: [], summary: { readable: 3, personal: [] } }
const confirmed = { ...inventoried, status: 'CONFIRMED', summary: { readable: 3, personal: ['a', 'b', 'c'] } }

let root: Root | null = null
let host: HTMLElement | null = null
let calls: Call[] = []

function stub(over: (url: string, method: string) => ReturnType<typeof json> | undefined = () => undefined) {
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body ?? null
    calls.push({ method, url, body, headers: (init?.headers ?? {}) as Record<string, string> })
    const custom = over(url, method)
    if (custom) return custom
    if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [] })
    if (url.endsWith('/v1/collections')) return json({ ok: true, collection: { ...inventoried, status: 'OPEN' } }, 201)
    if (url.endsWith('/v1/attachments')) return json({ ok: true }, 201)
    if (url.endsWith('/inventory')) return json({ ok: true, collection: inventoried })
    if (url.endsWith('/release')) return json({ ok: true, collection: inventoried, failed: [], growth: [] })
    if (url.endsWith('/confirm')) return json({ ok: true, collection: confirmed })
    if (url.endsWith('/v1/context')) return json({ ok: true, item: { id: 'ctx_1' } })
    if (url.endsWith('/v1/first-run')) return json({ ok: true, done: true })
    if (url.endsWith('/v1/library/auto-growth')) return json({
      on: false, problem: { reason: 'off', until: null }, counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
      preview: {
        purpose: 'library_auto_growth', provider: 'qwen', chains: { growth: ['qwen-a'], refine: ['qwen-a'] }, egress_host: 'dashscope.aliyuncs.com',
        window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: false,
        waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' }, backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
      },
    })
    return json({ ok: true })
  }))
}

async function draw(onDone = () => undefined) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<ToastProvider><FirstRun onDone={onDone} /></ToastProvider>); await new Promise((r) => setTimeout(r, 0)) })
  return host
}

afterEach(async () => {
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
  vi.unstubAllGlobals()
  await i18n.changeLanguage('zh-TW')
})

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)) })
const button = (text: string) => [...document.querySelectorAll('button')].find((b) => b.textContent === text)
const click = async (text: string) => {
  const b = button(text)
  expect(b, text).toBeTruthy()
  await act(async () => { b!.click(); await new Promise((r) => setTimeout(r, 0)) })
}
const heading = () => document.getElementById('sn-set-first-title')?.textContent
const unnamed = () => [...document.querySelectorAll<HTMLElement>('.sn-set-first button, .sn-set-first input:not([hidden])')]
  .filter((el) => el.tabIndex < 0 || !(el.textContent?.trim() || el.getAttribute('aria-label') || (el as HTMLInputElement).labels?.length))
  .map((el) => el.outerHTML.slice(0, 80))

async function type(input: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const choiceInput = (text: string) => {
  const l = [...document.querySelectorAll<HTMLLabelElement>('.sn-set-first__choice')].find((el) => el.textContent === text)
  expect(l, text).toBeTruthy()
  return l!.querySelector('input')!
}
const choose = async (text: string) => { await act(async () => { choiceInput(text).click() }) }
const profileTrigger = () => document.querySelectorAll('fieldset')[0]?.querySelector<HTMLButtonElement>('button[role="combobox"]') ?? document.querySelector<HTMLButtonElement>('button[role="combobox"]')!
const profileValue = () => profileTrigger().textContent
const chooseProfile = async (text: string) => {
  await act(async () => { profileTrigger().click() })
  const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent === text)
  expect(row, text).toBeTruthy()
  await act(async () => { row!.click() })
}
const goalInput = () => document.querySelector<HTMLInputElement>('.sn-set-first__field input')!
const otherInput = () => document.querySelector<HTMLInputElement>('.sn-set-first__other')

async function pickZip() {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  const file = new File(['PK'], 'instagram-someone.zip', { type: 'application/zip' })
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  await settle()
}

describe('first run', () => {
  it('walks tour → 連結社群 → 個人脈絡 → key, and every step has a way past it', async () => {
    stub()
    await draw()
    expect(heading()).toBe('Sai 是什麼')
    expect(document.body.textContent).toContain('檔案庫')
    await click('下一步')
    expect(heading()).toBe('連結社群')
    await click('略過')
    expect(heading()).toBe('個人脈絡')
    await click('略過')
    expect(heading()).toBe('加入一把模型金鑰')
    expect(calls.some((c) => c.url.endsWith('/v1/context') || c.url.endsWith('/v1/collections'))).toBe(false)
  })

  it('skipping 連結社群 uploads nothing; finishing marks the flow done once', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await click('略過')
    await click('略過')
    await click('略過')
    expect(done).toHaveBeenCalledTimes(1)
    expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(1)
    expect(calls.find((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')?.body).toMatchObject({ auto_organize: true })
    expect(calls.some((c) => c.url.endsWith('/v1/attachments'))).toBe(false)
  })

  it('shows the standing line with the switch on, the provider, the host and the cap', async () => {
    stub()
    await draw()
    await settle()
    expect(document.querySelector('[data-testid="first-run-auto"]')?.textContent).toContain('讓 Sai 自動整理新資料')
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('dashscope.aliyuncs.com')
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('8,000,000')
    expect(document.querySelector('[data-testid="first-run-auto"] [role="switch"]')?.getAttribute('aria-checked')).toBe('true')
  })

  it('Escape skips the whole flow and marks it done', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await act(async () => { document.querySelector('.sn-set-modal')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(done).toHaveBeenCalledTimes(1)
    expect(calls.some((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toBe(true)
  })

  it('keeps its keys from the workspace shortcuts on window, and Escape still skips', async () => {
    stub()
    const onDone = vi.fn()
    const el = await draw(onDone)
    const heard: string[] = []
    const listen = (e: KeyboardEvent) => heard.push(e.key)
    window.addEventListener('keydown', listen)
    try {
      const button = el.ownerDocument.querySelector<HTMLElement>('.sn-set-modal button')!
      for (const init of [{ key: '?' }, { key: '/' }, { key: 'k', ctrlKey: true }, { key: 't' }]) {
        await act(async () => { button.dispatchEvent(new KeyboardEvent('keydown', { ...init, bubbles: true })) })
      }
      expect(heard).toEqual([])
      await act(async () => { button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await new Promise((r) => setTimeout(r, 0)) })
      expect(heard).toEqual([])
      expect(onDone).toHaveBeenCalledTimes(1)
    } finally {
      window.removeEventListener('keydown', listen)
    }
  })

  it('writes one Personal Context line per answered question, merging multiple choices', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    expect(button('寫入並繼續')?.hasAttribute('disabled')).toBe(true)
    expect(button('略過')?.hasAttribute('disabled')).toBe(false)
    expect(document.querySelectorAll('.sn-set-first__field input')).toHaveLength(1)
    await chooseProfile('設計師')
    await choose('先講結論')
    await choose('多舉例')
    await type(goalInput(), '年底前跑完第一場半馬')
    await click('寫入並繼續')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { category: string }).category)).toEqual(['PROFILE', 'GOAL', 'PREFERENCE'])
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual(['我是設計師', '年底前跑完第一場半馬', '回答時請先講結論、多舉例'])
    expect(heading()).toBe('加入一把模型金鑰')
  })

  it('lets the single question hold one choice at a time, and clears it with the empty row', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('設計師')
    await chooseProfile('工程師')
    expect(profileValue()).toBe('工程師')
    await chooseProfile('—')
    expect(profileValue()).toBe('—')
    expect(button('寫入並繼續')?.hasAttribute('disabled')).toBe(true)
  })

  it('shows the free-text box only for 其他, and an empty 其他 counts as unanswered', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    expect(otherInput()).toBeNull()
    await chooseProfile('其他')
    expect(otherInput()).not.toBeNull()
    expect(otherInput()!.maxLength).toBe(200)
    expect(button('寫入並繼續')?.hasAttribute('disabled')).toBe(true)
    await type(otherInput()!, '園藝師')
    expect(button('寫入並繼續')?.hasAttribute('disabled')).toBe(false)
    await click('寫入並繼續')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual(['我是園藝師'])
  })

  it.each([
    ['zh-TW', '其他', '我是插畫家', '我是插畫家'],
    ['zh-TW', '其他', '插畫家', '我是插畫家'],
    ['en', 'Other', 'Illustrator', 'Who I am: Illustrator'],
    ['en', 'Other', 'I am an illustrator', 'Who I am: an illustrator'],
    ['en', 'Other', 'I amateur photographer', 'Who I am: I amateur photographer'],
  ])('%s 其他 "%s" typed as "%s" is written as "%s" without a doubled opening', async (lang, other, typed, written) => {
    stub()
    await act(async () => { await i18n.changeLanguage(lang) })
    await draw()
    await click(lang === 'en' ? 'Next' : '下一步')
    await click(lang === 'en' ? 'Skip' : '略過')
    await chooseProfile(other)
    await type(otherInput()!, typed)
    await click(lang === 'en' ? 'Save and continue' : '寫入並繼續')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual([written])
  })

  it.each([
    ['zh-TW', '其他', '我現在在做一個 app', '我現在在做：一個 app'],
    ['zh-TW', '其他', '我是社團幹部', '我現在在做：我是社團幹部'],
    ['en', 'Other', 'Right now I am working on a game', 'Right now I am working on: a game'],
  ])('%s project 其他 "%s" typed as "%s" is written as "%s"', async (lang, other, typed, written) => {
    stub()
    await act(async () => { await i18n.changeLanguage(lang) })
    await draw()
    await click(lang === 'en' ? 'Next' : '下一步')
    await click(lang === 'en' ? 'Skip' : '略過')
    const project = [...document.querySelectorAll('fieldset')][1]
    await act(async () => { [...project.querySelectorAll<HTMLLabelElement>('.sn-set-first__choice')].find((l) => l.textContent === other)!.querySelector('input')!.click() })
    await type(otherInput()!, typed)
    await click(lang === 'en' ? 'Save and continue' : '寫入並繼續')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual([written])
  })

  it('an English list keeps sentence case only at the start', async () => {
    stub()
    await act(async () => { await i18n.changeLanguage('en') })
    await draw()
    await click('Next')
    await click('Skip')
    await choose('Work projects')
    await choose('A startup or side business')
    await click('Save and continue')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual(['Right now I am working on: work projects, a startup or side business'])
  })

  it('the single question opens and picks with the keyboard', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    const trigger = profileTrigger()
    const key = async (k: string) => act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true })) })
    await act(async () => { trigger.focus() })
    await key('Enter')
    await key('ArrowDown')
    await key('Enter')
    expect(profileValue()).toBe('工程師')
  })

  it('keeps what was picked when the language changes, and writes the sentence in the new language', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await choose('先講結論')
    await choose('多舉例')
    await act(async () => { await i18n.changeLanguage('en') })
    expect(choiceInput('Conclusion first').checked).toBe(true)
    expect(choiceInput('More examples').checked).toBe(true)
    await click('Save and continue')
    await settle()
    const posts = calls.filter((c) => c.url.endsWith('/v1/context') && c.method === 'POST')
    expect(posts.map((c) => (c.body as { content: string }).content)).toEqual(['When you answer, please give the conclusion first, give more examples'])
    await act(async () => { await i18n.changeLanguage('zh-TW') })
  })

  it('a line that did not save stays, and a retry writes only that line', async () => {
    let fail = true
    stub((url, method) => (url.endsWith('/v1/context') && method === 'POST' && fail ? json({ ok: false, error: 'x' }, 500) : undefined))
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('設計師')
    await click('寫入並繼續')
    await settle()
    expect(heading()).toBe('個人脈絡')
    expect(document.body.textContent).toContain('有 1 條沒有存成功')
    fail = false
    await click('寫入並繼續')
    await settle()
    expect(heading()).toBe('加入一把模型金鑰')
  })
})

describe('keyboard and names', () => {
  it('every control on every step is tabbable and named', async () => {
    stub()
    await draw()
    expect(unnamed()).toEqual([])
    await click('下一步')
    expect(unnamed()).toEqual([])
    await click('略過')
    await chooseProfile('其他')
    expect(unnamed()).toEqual([])
    await click('略過')
    expect(heading()).toBe('加入一把模型金鑰')
    expect(unnamed()).toEqual([])
  })

  it('opens inside the workspace like SaiWorkspace mounts it: the page behind is inert, an open list is live and above', async () => {
    const workspace = document.createElement('div')
    workspace.className = 'v84r v84-workspace'
    workspace.innerHTML = '<div id="app"><button>今天</button></div>'
    document.body.appendChild(workspace)
    try {
      stub()
      await draw()
      const modal = document.querySelector<HTMLElement>('.sn-set-modal')!
      expect(modal.parentElement, 'takes the workspace theme').toBe(workspace)
      expect(workspace.querySelector<HTMLElement>('#app')!.inert).toBe(true)
      const redrawn = document.createElement('div')
      workspace.prepend(redrawn)
      await settle()
      expect(redrawn.inert).toBe(true)
      await click('下一步')
      await click('略過')
      await act(async () => { profileTrigger().click() })
      const option = document.querySelector<HTMLElement>('[role="option"]')!
      expect(option.closest('[inert]'), 'the open list takes clicks and is read').toBeNull()
      const list = [...workspace.children].find((el) => el.contains(option))!
      expect(modal.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING, 'drawn after the modal, so above it').toBeTruthy()
      await act(async () => { root?.unmount() })
      root = null
      expect(redrawn.inert, 'the page is live again after first run').toBe(false)
    } finally {
      workspace.remove()
    }
  })
})

describe('model key step', () => {
  it('is skipped when a key is already configured: the last step finishes the flow', async () => {
    stub((url) => (url.endsWith('/v1/providers') ? json({ ok: true, providers: [{ id: 'anthropic', label: 'Claude', credential: true, configured: true, enabled: true }] }) : undefined))
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(heading()).not.toBe('加入一把模型金鑰')
    expect(done).toHaveBeenCalledTimes(1)
  })
})

describe('連結社群', () => {
  it('keeps 「放進個人脈絡候選」 for a retry when confirming failed', async () => {
    let fail = true
    stub((url) => (url.endsWith('/release') && fail ? json({ ok: false, error: 'x' }, 500) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    expect(button('放進個人脈絡候選')).toBeTruthy()
    expect(button('選擇匯出檔')).toBeUndefined()
    fail = false
    await click('放進個人脈絡候選')
    await settle()
    expect(document.querySelector('[data-testid="first-social-done"]')).toBeTruthy()
  })

  it('sends the zip as an Instagram export, shows the count, and adds candidates only after the button', async () => {
    stub()
    await draw()
    await click('下一步')
    await pickZip()
    const upload = calls.find((c) => c.url.endsWith('/v1/attachments'))!
    expect(upload.headers['X-Sai-Source']).toBe('instagram')
    expect(upload.headers['X-Sai-Collection']).toBe('col_1')
    expect(document.body.textContent).toContain('找到 3 個月份的貼文')
    expect(calls.some((c) => c.url.endsWith('/confirm'))).toBe(false)
    await click('放進個人脈絡候選')
    await settle()
    expect(calls.some((c) => c.url.endsWith('/confirm'))).toBe(true)
    expect(document.querySelector('[data-testid="first-social-done"]')?.textContent).toContain('已放進 3 個候選')
    expect(document.body.textContent).toContain('不會用到')
    await click('下一步')
    expect(heading()).toBe('個人脈絡')
  })

  it('ends by pointing at the candidate list after an import, and not after a skip', async () => {
    stub()
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(done).toHaveBeenCalledWith(true)

    const skipped = vi.fn()
    await act(async () => { root?.unmount() })
    host?.remove()
    await draw(skipped)
    await click('全部略過')
    expect(skipped).toHaveBeenCalledWith(false)
  })

  it('says clearly when the zip is not an Instagram export, and can still be skipped', async () => {
    stub((url) => (url.endsWith('/v1/attachments') ? json({ ok: false, error: 'not_instagram_export' }, 400) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    expect(document.querySelector('[data-testid="first-social-error"]')?.textContent).toContain('找不到 Instagram 的貼文')
    expect(button('放進個人脈絡候選')).toBeUndefined()
    await click('略過')
    expect(heading()).toBe('個人脈絡')
  })
})

describe('連結社群: import records other programs hold', () => {
  const busy = (...files: string[]) => json({ ok: false, error: 'collection_busy', file: files[0], files }, 503)
  const error = () => document.querySelector('[data-testid="first-social-error"]')?.textContent
  const sentence = (names: string) => `另一個程式正在使用 Sai 的匯入紀錄檔 ${names}，所以這次匯入先停下。關掉那個程式，或等一下再匯入一次。`
  it.each<[string, Record<string, ReturnType<typeof json>>, string]>([
    ['one request names two', { '/inventory': busy('col_a.json', 'col_b.json') }, 'col_a.json、col_b.json'],
    ['the upload and the inventory each name one', { '/v1/attachments': busy('col_a.json'), '/inventory': busy('col_b.json') }, 'col_a.json、col_b.json'],
    ['both name the same one', { '/v1/attachments': busy('col_a.json'), '/inventory': busy('col_a.json') }, 'col_a.json'],
    ['only one is held', { '/inventory': busy('col_a.json') }, 'col_a.json'],
  ])('%s: lists each record once', async (_, replies, names) => {
    stub((url) => Object.entries(replies).find(([end]) => url.endsWith(end))?.[1])
    await draw()
    await click('下一步')
    await pickZip()
    expect(error()).toBe(sentence(names))
  })
})

describe('initial focus', () => {
  it('never starts on a skip button, where a stray Enter would end the flow', async () => {
    stub()
    await draw()
    expect(document.activeElement?.textContent).not.toBe('全部略過')
    await click('下一步')
    expect(document.activeElement?.textContent).not.toBe('略過')
  })
})

describe('going back', () => {
  const posts = (method: string) => calls.filter((c) => c.url.includes('/v1/context') && c.method === method)

  it('has no 上一步 on the first step, and goes back one step with one less bar lit', async () => {
    stub()
    await draw()
    expect(button('上一步')).toBeUndefined()
    expect(document.querySelector('.sn-set-orb')).toBeNull()
    await click('下一步')
    expect(document.querySelectorAll('.sn-set-steps i.is-on')).toHaveLength(2)
    await click('上一步')
    expect(heading()).toBe('Sai 是什麼')
    expect(document.querySelectorAll('.sn-set-steps i.is-on')).toHaveLength(1)
  })

  it('keeps typed text when going back and forth, without writing it', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('其他')
    await type(otherInput()!, '外加')
    await click('上一步')
    await click('略過')
    expect(profileValue()).toBe('其他')
    expect(otherInput()!.value).toBe('外加')
    expect(posts('POST')).toHaveLength(0)
  })

  it('does not write an unchanged line twice after going back', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('設計師')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    expect(profileValue()).toBe('設計師')
    await click('下一步')
    expect(heading()).toBe('加入一把模型金鑰')
    expect(posts('POST')).toHaveLength(1)
    expect(posts('PATCH')).toHaveLength(0)
  })

  it('edits the same item for a changed line, then remembers the new id', async () => {
    stub((url, method) => (url.endsWith('/v1/context/ctx_1') && method === 'PATCH' ? json({ ok: true, item: { id: 'ctx_2' } }) : undefined))
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('設計師')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    await chooseProfile('工程師')
    await click('寫入並繼續')
    await settle()
    expect(posts('PATCH').map((c) => [c.url.split('/').pop(), c.body])).toEqual([['ctx_1', { title: '我是工程師', content: '我是工程師' }]])
    await click('上一步')
    await chooseProfile('—')
    await click('寫入並繼續')
    await settle()
    expect(posts('DELETE').map((c) => c.url.split('/').pop())).toEqual(['ctx_2'])
    expect(posts('POST')).toHaveLength(1)
  })

  it('deletes a cleared line', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await type(goalInput(), '做個人知識工具')
    await click('寫入並繼續')
    await settle()
    await click('上一步')
    await type(goalInput(), '')
    await click('寫入並繼續')
    await settle()
    expect(posts('DELETE')).toHaveLength(1)
    expect(heading()).toBe('加入一把模型金鑰')
  })

  it('shows an import as done after going back, and asks for no second import', async () => {
    stub()
    await draw()
    await click('下一步')
    await pickZip()
    await click('放進個人脈絡候選')
    await settle()
    await click('下一步')
    await click('上一步')
    expect(heading()).toBe('連結社群')
    expect(document.querySelector('[data-testid="first-social-done"]')?.textContent).toContain('已放進 3 個候選')
    expect(button('選擇匯出檔')).toBeUndefined()
    expect(button('放進個人脈絡候選')).toBeUndefined()
    expect(calls.filter((c) => c.url.endsWith('/v1/collections') && c.method === 'POST')).toHaveLength(1)
  })

  it('disables 上一步 while the lines are being written', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/v1/context')) { await gate; return json({ ok: true, item: { id: 'ctx_1' } }) }
      if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [] })
      return json({ ok: true })
    }))
    await draw()
    await click('下一步')
    await click('略過')
    await chooseProfile('設計師')
    await click('寫入並繼續')
    expect(button('上一步')?.hasAttribute('disabled')).toBe(true)
    release()
    await settle()
  })

  it('disables 上一步 while a social export uploads', async () => {
    let release: () => void = () => undefined
    const gate = new Promise<void>((r) => { release = r })
    stub((url) => (url.endsWith('/v1/attachments') ? (gate.then(() => json({ ok: true }, 201)) as unknown as ReturnType<typeof json>) : undefined))
    await draw()
    await click('下一步')
    await pickZip()
    expect(button('上一步')?.hasAttribute('disabled')).toBe(true)
    release()
    await settle()
  })

  it('after saving a key, redraws the standing line and asks a pay-per-use cap before first run finishes', async () => {
    let paid = false
    stub((url, method) => {
      if (url.endsWith('/v1/providers/keys') && method === 'POST') {
        paid = true
        return json({ ok: true, written: ['anthropic'] })
      }
      if (url.endsWith('/v1/library/auto-growth')) {
        return json({
          on: false, problem: { reason: 'off', until: null },
          counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
          preview: {
            purpose: 'library_auto_growth',
            provider: paid ? 'anthropic' : 'local_openai_compatible',
            chains: { growth: ['m'], refine: ['m'] },
            egress_host: paid ? 'api.anthropic.com' : '127.0.0.1',
            window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: paid,
            waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
            backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
          },
        })
      }
      return undefined
    })
    const done = vi.fn()
    await draw(done)
    await settle()
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('127.0.0.1')
    await click('下一步')
    await click('略過')
    await click('略過')
    const key = document.querySelector<HTMLInputElement>('input[type="password"]')!
    await type(key, 'sk-ant-test')
    await click('儲存')
    await settle()
    expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(0)
    expect(done).not.toHaveBeenCalled()
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('api.anthropic.com')
    expect(document.querySelector('[data-testid="first-run-auto-cap"]')).toBeTruthy()
    expect(document.querySelector('[data-testid="first-run-auto-price"]')).toBeTruthy()
    await type(document.querySelector<HTMLInputElement>('[data-testid="first-run-auto-cap"] input, input[data-testid="first-run-auto-cap"]')!, '1000000')
    await type(document.querySelector<HTMLInputElement>('[data-testid="first-run-auto-price"] input, input[data-testid="first-run-auto-price"]')!, '0.5')
    await click('完成')
    await settle()
    const posted = calls.find((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')
    expect(posted?.body).toMatchObject({ auto_organize: true, max_tokens: 1000000, price_per_mtok_usd: 0.5 })
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('after a key save that reloads a configured pay-per-use card, stays on the cap ask and finishes', async () => {
    let paid = false
    stub((url, method) => {
      if (url.endsWith('/v1/providers')) {
        return json({
          ok: true,
          providers: paid
            ? [{ id: 'anthropic', label: 'Claude', credential: true, configured: true, enabled: true }]
            : [],
        })
      }
      if (url.endsWith('/v1/providers/keys') && method === 'POST') {
        paid = true
        return json({ ok: true, written: ['anthropic'] })
      }
      if (url.endsWith('/v1/library/auto-growth')) {
        return json({
          on: false, problem: { reason: 'off', until: null },
          counts: { pending: 0, done: 0, skipped: 0, uncertain: 0, failed: 0 }, grant: null,
          preview: {
            purpose: 'library_auto_growth',
            provider: paid ? 'anthropic' : 'local_openai_compatible',
            chains: { growth: ['m'], refine: ['m'] },
            egress_host: paid ? 'api.anthropic.com' : '127.0.0.1',
            window_chars: 3500, default_tokens: 8000000, max_ttl_hours: 720, pay_per_use: paid,
            waiting: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
            backfill: { sources: 0, calls: 0, tokens: 0, scope: 'none' },
          },
        })
      }
      return undefined
    })
    const done = vi.fn()
    await draw(done)
    await settle()
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('127.0.0.1')
    await click('下一步')
    await click('略過')
    await click('略過')
    const key = document.querySelector<HTMLInputElement>('input[type="password"]')!
    await type(key, 'sk-ant-test')
    await click('儲存')
    await settle()
    expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(0)
    expect(done).not.toHaveBeenCalled()
    expect(document.querySelector('[data-testid="first-run-auto-route"]')?.textContent).toContain('api.anthropic.com')
    expect(document.querySelector('[data-testid="first-run-auto-cap"]')).toBeTruthy()
    expect(document.querySelector('[data-testid="first-run-auto-price"]')).toBeTruthy()
    expect(button('完成')).toBeTruthy()
    await type(document.querySelector<HTMLInputElement>('[data-testid="first-run-auto-cap"] input, input[data-testid="first-run-auto-cap"]')!, '1000000')
    await type(document.querySelector<HTMLInputElement>('[data-testid="first-run-auto-price"] input, input[data-testid="first-run-auto-price"]')!, '0.5')
    await click('完成')
    await settle()
    const posted = calls.find((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')
    expect(posted?.body).toMatchObject({
      auto_organize: true, max_tokens: 1000000, price_per_mtok_usd: 0.5,
      provider: 'anthropic', egress_host: 'api.anthropic.com',
    })
    expect(done).toHaveBeenCalledTimes(1)
  })

  it('clears the key box when leaving the key step', async () => {
    stub()
    await draw()
    await click('下一步')
    await click('略過')
    await click('略過')
    const key = document.querySelector<HTMLInputElement>('input[type="password"]')!
    await type(key, 'sk-secret')
    await click('上一步')
    await click('略過')
    expect(document.querySelector<HTMLInputElement>('input[type="password"]')!.value).toBe('')
  })
})

describe('model step: ChatGPT subscription', () => {
  type State = 'SIGNED_IN' | 'SIGNED_OUT' | 'NOT_CHATGPT' | 'NOT_FOUND'
  const codex = (state: State, inProgress = false, enabled = true) => ({
    id: 'codex_subscription', label: 'GPT 訂閱', kind: 'subscription', credential: null,
    configured: state === 'SIGNED_IN', enabled, login: { state, in_progress: inProgress },
  })
  const serve = (state: () => State, inProgress: () => boolean = () => false, enabled = true) => {
    let on = enabled
    stub((url, method) => {
      if (url.endsWith('/v1/providers')) return json({ ok: true, providers: [codex(state(), inProgress(), on)] })
      if (url.endsWith('/v1/providers/codex_subscription/login') && method === 'POST') return json({ ok: true, login: 'started', providers: [codex(state(), true, on)] })
      if (url.endsWith('/v1/providers/codex_subscription/settings') && method === 'POST') {
        on = true
        return json({ ok: true, check: null, providers: [codex(state(), inProgress(), on)] })
      }
      return undefined
    })
  }
  const enableCalls = () => calls.filter((c) => c.url.endsWith('/v1/providers/codex_subscription/settings'))
  const toModelStep = async () => {
    await click('下一步')
    await click('略過')
    await click('略過')
  }
  const loginCalls = () => calls.filter((c) => c.url.endsWith('/login'))

  it('offers the subscription first, and without Codex explains the install and still lets a key or skip through', async () => {
    serve(() => 'NOT_FOUND')
    const done = vi.fn()
    await draw(done)
    await toModelStep()
    expect(heading()).toBe('連接一個模型')
    const labels = [...document.querySelectorAll('.sn-set-first__choice')].map((l) => l.textContent)
    expect(labels).toEqual(['用我的 ChatGPT 訂閱', '貼上 API 金鑰'])
    expect(choiceInput('用我的 ChatGPT 訂閱').checked).toBe(true)
    expect(document.body.textContent).toContain('這台電腦找不到 Codex')
    expect(document.querySelector<HTMLAnchorElement>('a[href="https://github.com/openai/codex"]')?.textContent).toBe('安裝 Codex')
    expect(button('用 ChatGPT 登入')).toBeUndefined()
    await choose('貼上 API 金鑰')
    expect(document.querySelector('input[type="password"]')).toBeTruthy()
    await choose('用我的 ChatGPT 訂閱')
    await click('略過')
    expect(done).toHaveBeenCalledTimes(1)
    expect(loginCalls()).toEqual([])
  })

  it('starts the Settings sign-in, shows 登入中, and moves on by itself once signed in with ChatGPT', async () => {
    let state: State = 'SIGNED_OUT'
    let running = false
    serve(() => state, () => running)
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      const done = vi.fn()
      await draw(done)
      await toModelStep()
      expect(document.body.textContent).toContain('用你的 ChatGPT 帳號登入 Codex')
      running = true
      await click('用 ChatGPT 登入')
      expect(loginCalls().map((c) => c.method)).toEqual(['POST'])
      expect(document.querySelector('.sn-set-first [role="status"]')?.textContent).toBe('登入中。請在瀏覽器完成 ChatGPT 登入。')
      expect(button('登入中…')?.disabled).toBe(true)
      await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
      expect(done).not.toHaveBeenCalled()
      state = 'SIGNED_IN'
      running = false
      await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
      await settle()
      expect(done).toHaveBeenCalledTimes(1)
      expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('after five minutes of waiting reads the state once more and offers the sign-in again', async () => {
    let running = false
    serve(() => 'SIGNED_OUT', () => running)
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    try {
      const done = vi.fn()
      await draw(done)
      await toModelStep()
      running = true
      await click('用 ChatGPT 登入')
      expect(button('登入中…')?.disabled).toBe(true)
      const reads = () => calls.filter((c) => c.url.endsWith('/v1/providers')).length
      await act(async () => { await vi.advanceTimersByTimeAsync(5 * 60 * 1000) })
      const before = reads()
      await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
      await settle()
      expect(reads()).toBe(before + 1)
      expect(document.querySelector('.sn-set-first [role="status"]')).toBeNull()
      expect(button('用 ChatGPT 登入')?.disabled).toBe(false)
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
      expect(reads()).toBe(before + 1)
      await click('用 ChatGPT 登入')
      expect(loginCalls().map((c) => c.method)).toEqual(['POST', 'POST'])
      expect(button('登入中…')?.disabled).toBe(true)
      expect(done).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('checks again after Codex is installed and then offers the sign-in, with no reload', async () => {
    let state: State = 'NOT_FOUND'
    serve(() => state)
    await draw()
    await toModelStep()
    expect(button('用 ChatGPT 登入')).toBeUndefined()
    state = 'SIGNED_OUT'
    await click('我裝好了，重新檢查')
    await settle()
    expect(document.body.textContent).not.toContain('這台電腦找不到 Codex')
    expect(button('用 ChatGPT 登入')?.disabled).toBe(false)
    expect(button('我裝好了，重新檢查')).toBeUndefined()
    expect(document.body.textContent).not.toContain('還是找不到 Codex')
    expect(loginCalls()).toEqual([])
  })

  it('says so when the recheck still finds no Codex', async () => {
    serve(() => 'NOT_FOUND')
    await draw()
    await toModelStep()
    expect(document.querySelector('.sn-set-first [role="status"]')).toBeNull()
    await click('我裝好了，重新檢查')
    await settle()
    expect(document.querySelector('.sn-set-first [role="status"]')?.textContent).toBe('還是找不到 Codex。')
    expect(button('我裝好了，重新檢查')?.disabled).toBe(false)
  })

  it('switches the subscription on and finishes the first run once, even when the page redraws during the switch', async () => {
    let state: State = 'SIGNED_OUT'
    let running = false
    serve(() => state, () => running, false)
    let release = () => {}
    const held = new Promise<void>((r) => { release = r })
    const served = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/v1/providers/codex_subscription/settings')) await held
      return served(input, init)
    }))
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      const done = vi.fn()
      await draw(() => done())
      await toModelStep()
      running = true
      await click('用 ChatGPT 登入')
      state = 'SIGNED_IN'
      running = false
      await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
      await act(async () => { root?.render(<ToastProvider><FirstRun onDone={() => done()} /></ToastProvider>) })
      await click('使用這個訂閱')
      release()
      await settle()
      expect(enableCalls()).toHaveLength(1)
      expect(done).toHaveBeenCalledTimes(1)
      expect(calls.filter((c) => c.url.endsWith('/v1/first-run') && c.method === 'POST')).toHaveLength(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('on a fresh install, where the subscription ships switched off, offers it and switches it on after the sign-in', async () => {
    let state: State = 'SIGNED_OUT'
    let running = false
    serve(() => state, () => running, false)
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      const done = vi.fn()
      await draw(done)
      await toModelStep()
      expect(heading()).toBe('連接一個模型')
      expect(choiceInput('用我的 ChatGPT 訂閱').checked).toBe(true)
      running = true
      await click('用 ChatGPT 登入')
      expect(enableCalls()).toEqual([])
      state = 'SIGNED_IN'
      running = false
      await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
      await settle()
      expect(enableCalls().map((c) => [c.method, c.body])).toEqual([['POST', { enabled: true }]])
      expect(done).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps the step when Codex is signed in but the subscription is off, and picking it switches it on', async () => {
    serve(() => 'SIGNED_IN', () => false, false)
    const done = vi.fn()
    await draw(done)
    await toModelStep()
    expect(heading()).toBe('連接一個模型')
    expect(document.body.textContent).toContain('這台電腦的 Codex 已用 ChatGPT 登入')
    expect(button('用 ChatGPT 登入')).toBeUndefined()
    await settle()
    expect(enableCalls()).toEqual([])
    expect(done).not.toHaveBeenCalled()
    await click('使用這個訂閱')
    await settle()
    expect(enableCalls().map((c) => c.body)).toEqual([{ enabled: true }])
    expect(done).toHaveBeenCalledTimes(1)
    expect(loginCalls()).toEqual([])
  })


  it('rejects a Codex signed in with an API key and asks for the ChatGPT account', async () => {
    serve(() => 'NOT_CHATGPT')
    const done = vi.fn()
    await draw(done)
    await toModelStep()
    expect(document.querySelector('.sn-set-first [role="alert"]')?.textContent).toBe('Codex 目前用 API 金鑰登入，Sai 不會使用。請用 ChatGPT 帳號登入。')
    expect(button('用 ChatGPT 登入')?.disabled).toBe(false)
    expect(done).not.toHaveBeenCalled()
  })

  it('is skipped like a configured key when this computer is already signed in with ChatGPT', async () => {
    serve(() => 'SIGNED_IN')
    const done = vi.fn()
    await draw(done)
    await click('下一步')
    await click('略過')
    await click('略過')
    expect(heading()).not.toBe('連接一個模型')
    expect(done).toHaveBeenCalledTimes(1)
    expect(loginCalls()).toEqual([])
  })

  it('names every control and reaches them with the keyboard, in both languages', async () => {
    serve(() => 'SIGNED_OUT')
    await draw()
    await toModelStep()
    expect(unnamed()).toEqual([])
    expect([choiceInput('用我的 ChatGPT 訂閱'), choiceInput('貼上 API 金鑰')].map((r) => r.tabIndex)).toEqual([0, 0])
    await act(async () => { await i18n.changeLanguage('en') })
    expect(heading()).toBe('Connect a model')
    expect(button('Sign in with ChatGPT')).toBeTruthy()
    expect(unnamed()).toEqual([])
  })
})
