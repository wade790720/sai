/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { LibraryRetrieval } from '../../../lib/runtimeApi'
import { RetrievalConsent } from './RetrievalConsent'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Call = { method: string; url: string; body: Record<string, unknown> | null }
const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body })

const grant = { id: 'grant_r1', expires_at: '2026-12-07T00:00:00+00:00', max_tokens: 20_000_000, used_calls: 3, used_tokens_est: 4200 }
const offer: LibraryRetrieval = {
  purpose: 'library_retrieval', provider: 'local_retrieval', models: ['Qwen/Qwen3-Embedding-0.6B', 'Qwen/Qwen3-Reranker-0.6B'],
  egress_host: '127.0.0.1', local: true, scope: { passages: 673, chars: 410_000 }, index: { rows: 0, pending: 673 }, grant: null, problem: null, download: 'a1b2c3d4',
}

let root: Root | null = null
let host: HTMLElement | null = null

async function draw(previews: (LibraryRetrieval | { error: string; status: number })[], calls: Call[], post: { status: number; body: unknown } = { status: 201, body: { grant } }) {
  let served = 0
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    calls.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : null })
    if (url.endsWith('/v1/library/retrieval')) {
      const next = previews[Math.min(served++, previews.length - 1)]
      return 'error' in next ? json({ ok: false, error: next.error }, next.status) : json({ ok: true, ...next })
    }
    if (url.endsWith('/v1/library/grants')) return json(post.body, post.status)
    return json({ ok: true, grant: null })
  }))
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => { root?.render(<RetrievalConsent />); await new Promise((r) => setTimeout(r, 0)) })
  return host
}

afterEach(async () => {
  await act(async () => { root?.unmount() })
  host?.remove()
  root = null; host = null
  vi.unstubAllGlobals()
})

const q = (el: HTMLElement, id: string) => el.querySelector<HTMLElement>(`[data-testid="v85-retrieval-${id}"]`)
const click = async (el: Element | null | undefined) => {
  expect(el).toBeTruthy()
  await act(async () => { (el as HTMLElement).click(); await new Promise((r) => setTimeout(r, 0)) })
}
const showDetail = async (el: HTMLElement) => {
  const btn = q(el, 'detail')
  if (btn?.getAttribute('aria-expanded') !== 'true') await click(btn)
}

describe('用語意找資料', () => {
  it('without a grant says what is sent and to whom, and turns on only after the box is ticked, sending what it shows', async () => {
    const calls: Call[] = []
    const el = await draw([offer, { ...offer, grant, index: { rows: 10, pending: 663 } }], calls)
    expect(el.textContent).not.toContain('2.7 GB')
    expect(q(el, 'status')?.textContent).toContain('現在只比對字面')
    expect(q(el, 'sent')).toBeNull()
    await showDetail(el)
    expect(q(el, 'sent')?.textContent).toContain('673 段')
    expect(q(el, 'sent')?.textContent).toContain('Qwen/Qwen3-Reranker-0.6B')
    expect(el.textContent).toContain('最多 20 個候選段落')
    expect(q(el, 'not-sent')?.textContent).toContain('「關於你」裡會影響回答的條目也會送去比對')
    expect(q(el, 'not-sent')?.textContent).toContain('不會送出：回答、對話紀錄。')
    expect(q(el, 'index')?.textContent).toBe('索引已建 0 筆，還有 673 筆沒建。')
    expect(q(el, 'open')?.hasAttribute('disabled')).toBe(true)
    expect(el.querySelector('label.tg')?.textContent).toContain('我同意')

    await click(q(el, 'agree'))
    expect(q(el, 'open')?.hasAttribute('disabled')).toBe(false)
    await click(q(el, 'open'))

    const post = calls.find((c) => c.method === 'POST')
    expect(post?.url).toMatch(/\/v1\/library\/grants$/)
    expect(post?.body).toEqual({ consent: { purpose: 'library_retrieval', provider: 'local_retrieval', models: ['Qwen/Qwen3-Embedding-0.6B', 'Qwen/Qwen3-Reranker-0.6B'], egress_host: '127.0.0.1', download: 'a1b2c3d4' } })
    expect(q(el, 'on')?.textContent).toContain('已開啟')
    expect(q(el, 'close')).toBeTruthy()
    expect(q(el, 'open')).toBeNull()
  })

  it("on a hosted retrieval server names Sai's own service and its host", async () => {
    const el = await draw([{ ...offer, egress_host: 'retrieval.sai.example', local: false }], [])
    await showDetail(el)
    const sent = q(el, 'sent')?.textContent ?? ''
    expect(sent).toContain('Sai 自己的檢索服務（retrieval.sai.example）')
    expect(sent).toContain('不會送到其他公司')
    expect(sent).not.toContain('這台電腦')
    expect(q(el, 'where')?.textContent).toBe('要送出這台電腦')
    expect(q(el, 'not-sent')?.textContent).toBe('不會送出：回答、個人脈絡、對話紀錄。')
  })

  it("on this computer says the text stays here, never the engine's config name", async () => {
    const calls: Call[] = []
    const el = await draw([offer, { ...offer, grant }], calls)
    await showDetail(el)
    const sent = q(el, 'sent')?.textContent ?? ''
    expect(sent).toContain('這台電腦上的 Sai 自己的檢索服務（127.0.0.1）')
    expect(q(el, 'where')?.textContent).toBe('要交給本機的模型')
    expect(sent).toContain('文字留在這台電腦，不會送到網路上的伺服器')
    expect(sent).toContain('同意會自動延長')
    expect(sent).toContain('只有要下載新模型時，才會先問你')
    expect(sent).toContain('Qwen/Qwen3-Embedding-0.6B')
    expect(sent).not.toContain('local_retrieval')
    expect(el.querySelector('label.tg')?.textContent).toContain('我同意把上面寫的內容送給 Sai 自己的檢索服務')
    await click(q(el, 'agree'))
    await click(q(el, 'open'))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ consent: {
      purpose: 'library_retrieval', provider: 'local_retrieval', models: offer.models, egress_host: '127.0.0.1', download: 'a1b2c3d4' } })
  })

  it('on a changed model says the old index is gone and the archive is sent again after the next consent', async () => {
    const el = await draw([{ ...offer, problem: 'engine_changed' }], [])
    expect(q(el, 'problem')?.textContent).toContain('舊的索引就刪掉了')
    expect(q(el, 'problem')?.textContent).toContain('用新的模型重建索引')
  })

  it.each([
    ['quota_exhausted', '額度用完了', '到「設定」看這個服務'],
    ['missing_key', '沒有可用的金鑰', '重新啟動 Sai'],
    ['timeout', '超過 10 秒沒有回應', '稍後再問一次'],
    ['unreachable', '檢索服務沒有回應', '重新啟動 Sai'],
    ['host_unreachable', '另一台主機上的檢索服務沒有回應', '稍後再問一次'],
  ])('while the grant stays on, %s says the search used words, why, and what to do', async (reason, why, action) => {
    const el = await draw([{ ...offer, grant, fallback: reason, index: { rows: 673, pending: 0 } }], [])
    const line = q(el, 'fallback')
    expect(line?.getAttribute('data-reason')).toBe(reason)
    expect(line?.textContent).toContain('只用字面比對')
    expect(line?.textContent).toContain(why)
    expect(line?.textContent).toContain(action)
    expect(line?.textContent).not.toContain(reason)
    expect(q(el, 'on')?.textContent).toContain('已開啟')
  })

  it('before the click says how much the first time downloads and from where, on this computer only', async () => {
    const el = await draw([offer], [])
    await showDetail(el)
    for (const said of ['2.7 GB', '0.3 GB', '2.4 GB', 'pypi.org', 'download.pytorch.org', 'huggingface.co', 'RTX 50 系列還不支援']) expect(q(el, 'download')?.textContent).toContain(said)
    await act(async () => { root?.unmount() })
    const hosted = await draw([{ ...offer, egress_host: 'retrieval.sai.example', local: false }], [])
    await showDetail(hosted)
    expect(q(hosted, 'download')).toBeNull()
  })

  it.each([
    [{ state: 'absent' }, '正在啟動檢索服務'],
    [{ state: 'installing', step: 'check' }, '正在檢查已經裝好的檢索服務'],
    [{ state: 'installing', step: 'torch' }, '第 2 步，共 4 步：下載並安裝 PyTorch'],
    [{ state: 'downloading' }, '第 4 步，共 4 步：下載模型'],
    [{ state: 'starting' }, '正在啟動檢索服務'],
  ] as const)('while the service is %j shows the step, not a fault, and keeps reading until it is ready', async (setup, words) => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      const wait = { ...offer, grant, fallback: 'unreachable', setup }
      const el = await draw([wait, wait, wait, wait, wait, wait, { ...offer, grant, fallback: null, setup: { state: 'ready' }, index: { rows: 673, pending: 0 } }], [])
      expect(q(el, 'setup')?.textContent).toContain(words)
      expect(q(el, 'fallback')).toBeNull()
      for (let i = 0; i < 6; i++) await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
      expect(q(el, 'setup')).toBeNull()
      await showDetail(el)
      expect(q(el, 'index')?.textContent).toContain('673')
    } finally { vi.useRealTimers() }
  })

  it.each([
    ['disk_full', '磁碟空間不夠'], ['no_network', '連不上網路'], ['python', 'Python 3.10 到 3.13'],
    ['vc_redist', 'Visual C++'], ['gpu', '不能在這張顯示卡上執行'], ['stopped', '中途停止'], ['something new', '中途停止'],
  ])('a setup that failed with %s says why, where the log is, and tries again on the button', async (reason, words) => {
    const calls: Call[] = []
    const el = await draw([{ ...offer, grant, fallback: 'unreachable', setup: { state: 'failed', reason, log: 'C:/x/install.log' } },
      { ...offer, grant, setup: { state: 'installing', step: 'environment' } }], calls)
    expect(q(el, 'setup-failed')?.textContent).toContain(words)
    expect(q(el, 'setup-failed')?.textContent).toContain('C:/x/install.log')
    expect(q(el, 'fallback')).toBeNull()
    await click(q(el, 'setup-retry'))
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.url.replace(/^.*\/v1/, '/v1'))).toEqual(['/v1/library/retrieval/retry'])
    expect(q(el, 'setup-failed')).toBeNull()
    expect(q(el, 'setup')?.textContent).toContain('第 1 步')
  })

  it('asks again, with the download text, when the earlier consent never named the download', async () => {
    const calls: Call[] = []
    const el = await draw([{ ...offer, grant, fallback: 'unreachable', problem: 'download', setup: { state: 'absent' } },
      { ...offer, grant, setup: { state: 'installing', step: 'environment' } }], calls)
    expect(q(el, 'problem')?.textContent).toContain('上次的同意沒有提到這次下載')
    await showDetail(el)
    expect(q(el, 'download')?.textContent).toContain('2.7 GB')
    expect(q(el, 'fallback')).toBeNull()
    expect(q(el, 'setup')).toBeNull()
    await click(q(el, 'agree'))
    await click(q(el, 'open'))
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({ consent: { download: 'a1b2c3d4' } })
    expect(q(el, 'setup')?.textContent).toContain('第 1 步')
  })

  it('a hybrid grant with no fallback adds no extra line', async () => {
    const el = await draw([{ ...offer, grant, fallback: null, index: { rows: 673, pending: 0 } }], [])
    expect(q(el, 'fallback')).toBeNull()
    expect(q(el, 'on')?.textContent).toContain('已開啟')
  })

  it('under a valid grant shows on, the expiry day, the use, and revokes through the route when turned off', async () => {
    const calls: Call[] = []
    const el = await draw([{ ...offer, grant, index: { rows: 673, pending: 0 } }, offer], calls)
    expect(q(el, 'on')?.textContent).toContain('已開啟')
    expect(q(el, 'on')?.textContent).toContain('4,200')
    expect(q(el, 'on')?.textContent).toContain(new Date(grant.expires_at).toLocaleDateString('zh-TW'))
    await click(q(el, 'close'))
    const revoke = calls.find((c) => c.url.endsWith('/v1/library/grants/grant_r1/revoke'))
    expect(revoke?.method).toBe('POST')
    expect(q(el, 'on')).toBeNull()
    await showDetail(el)
    expect(q(el, 'open')).toBeTruthy()
  })

  it.each([
    ['grant_expired', '已到期'],
    ['token_budget', '用完額度'],
    ['engine_changed', '和你同意的不同'],
    ['cost_budget', '用完金額上限'],
    ['weights', '下載新模型'],
  ])('says in plain words why %s stopped it, with no code on screen, and lets the person agree again', async (problem, words) => {
    const el = await draw([{ ...offer, problem }], [])
    expect(q(el, 'problem')?.textContent).toContain(words)
    expect(q(el, 'problem')?.textContent).not.toContain(problem)
    await showDetail(el)
    await click(q(el, 'agree'))
    expect(q(el, 'open')?.hasAttribute('disabled')).toBe(false)
  })

  it('still offers 關閉 when the backend keeps a grant that it will not use (engine_changed)', async () => {
    const calls: Call[] = []
    const el = await draw([{ ...offer, grant, problem: 'engine_changed' }, offer], calls)
    expect(q(el, 'problem')?.textContent).toContain('和你同意的不同')
    await click(q(el, 'close'))
    expect(calls.some((c) => c.url.endsWith('/v1/library/grants/grant_r1/revoke'))).toBe(true)
  })

  it('stops polling the index after three polls in a row show no progress', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    try {
      const calls: Call[] = []
      const stuck = { ...offer, grant, index: { rows: 5, pending: 10 } }
      const el = await draw([stuck], calls)
      expect(q(el, 'on')).toBeTruthy()
      const reads = () => calls.filter((c) => c.url.endsWith('/v1/library/retrieval')).length
      for (let i = 0; i < 6; i++) await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
      expect(reads()).toBe(4)
    } finally { vi.useRealTimers() }
  })

  it('without the retrieval service explains what is missing and cannot turn on', async () => {
    const el = await draw([{ error: 'not_available', status: 404 }], [])
    expect(q(el, 'missing')?.textContent).toContain('還沒有設定 Sai 自己的檢索服務')
    expect(q(el, 'open')?.hasAttribute('disabled')).toBe(true)
    expect(q(el, 'agree')?.hasAttribute('disabled')).toBe(true)
  })

  it.each([
    ['no scope', { ...offer, scope: undefined }],
    ['no index', { ...offer, index: undefined }],
    ['no models', { ...offer, models: undefined }],
    ['a grant without a cap', { ...offer, grant: { ...grant, max_tokens: undefined } }],
  ])('shows a read error, not a crash, when the response has %s', async (_name, bad) => {
    const el = await draw([bad as unknown as LibraryRetrieval], [])
    expect(q(el, 'sent')).toBeNull()
    expect(el.querySelector('[role="alert"]')?.textContent).toContain('重試')
    expect(q(el, 'open')).toBeNull()
  })

  it('on consent_mismatch reads the preview again, asks the person to look again and does not resend', async () => {
    const calls: Call[] = []
    const changed = { ...offer, egress_host: 'other.example.com' }
    const el = await draw([offer, changed], calls, { status: 409, body: { ok: false, error: 'consent_mismatch' } })
    await showDetail(el)
    await click(q(el, 'agree'))
    await click(q(el, 'open'))
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
    expect(q(el, 'note')?.textContent).toContain('剛剛變了')
    expect(q(el, 'sent')?.getAttribute('data-host')).toBe('other.example.com')
    expect((q(el, 'agree') as HTMLInputElement).checked).toBe(false)
    expect(q(el, 'open')?.hasAttribute('disabled')).toBe(true)
  })
})
