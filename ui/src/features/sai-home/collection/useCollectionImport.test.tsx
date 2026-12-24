/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import '../../../i18n'
import { ImportReport, ImportZone } from '../../v84/library/LibraryImport'
import { useCollectionImport } from './useCollectionImport'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const collection = {
  id: 'col_1', name: '', status: 'INVENTORIED', file_count: 1, summary: null,
  items: [{ path: 'a.md', folder: '', kind: 'md', status: 'STAGED', run_id: 'run_a' }],
}
let root: Root | null = null
let answers: Record<string, [number, unknown][]>
let sent: string[]

const Screen = () => <ImportZone imp={useCollectionImport()}><ImportReport /></ImportZone>

/** Each request takes the next answer of its path; the last one repeats. */
async function importOne(replies: typeof answers, names = ['a.md']) {
  answers = { '/v1/collections': [[201, { collection }]], '/v1/attachments': [[201, {}]], ...replies }
  sent = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), 'http://sai.test').pathname
    sent.push(path)
    const list = answers[path]
    const [status, body] = list.length > 1 ? list.shift()! : list[0]
    return { ok: status < 400, status, json: async () => body }
  }))
  const host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  await act(async () => { root!.render(<Screen />) })
  const input = host.querySelector('input[type="file"]')!
  Object.defineProperty(input, 'files', { value: names.map((name) => new File(['x'], name)), configurable: true })
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); await new Promise((r) => setTimeout(r, 20)) })
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

it('says when the files are stored but not active, and tries the activation again', async () => {
  const failed = { error: 'activation_failed', failed: [] }
  const host = await importOne({ '/v1/collections/col_1/inventory': [[200, { collection, activation_error: failed }], [200, { collection }]] })
  const line = () => host.querySelector('[data-testid="v85-lib-import-inactive"]')
  expect(host.querySelector('[data-testid="v85-lib-import-rows"]')?.textContent).toContain('已放進檔案庫')
  expect(line()?.textContent).toContain('檔案已經存好，但有些沒有啟用成功。')
  await act(async () => { line()!.querySelector('button')!.click(); await new Promise((r) => setTimeout(r, 20)) })
  expect(sent.filter((p) => p.endsWith('/inventory'))).toHaveLength(2)
  expect(line()).toBeNull()
})

it('answers one file with one sentence and no counts, and leads to the copy already there', async () => {
  const items = [{ ...collection.items[0], same_bytes_as: 'source.ingest.old' }]
  const host = await importOne({ '/v1/collections/col_1/inventory': [[200, { collection: { ...collection, items } }]] })
  expect(host.querySelector('[role="status"]')?.textContent).toBe('a.md 已經在檔案庫，沒有再存一份。 打開')
  expect(host.querySelector('li [data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.old')
})

it('says once that the runtime did not answer for one file', async () => {
  const host = await importOne({ '/v1/collections/col_1/inventory': [[500, { ok: false, error: 'boom' }]] })
  expect(host.querySelectorAll('[role="status"] p, [data-testid="v85-lib-import-rows"] li')).toHaveLength(1)
})

it('a held file is named, and the files that were stored are not called stopped', async () => {
  const items = ['a.md', 'b.md'].map((path) => ({ ...collection.items[0], path, run_id: `run_${path}` }))
  const host = await importOne({
    '/v1/attachments': [[201, {}], busy, [201, {}]],
    '/v1/collections/col_1/inventory': [[200, { collection: { ...collection, items } }]],
  }, ['a.md', 'c.md', 'b.md'])
  const summary = host.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent ?? ''
  expect(summary).toContain('匯入完成：新增 2 份原件，0 份已在檔案庫，1 份沒有匯入。')
  expect(summary).toContain('沒有匯入的檔案：c.md。另一個程式正在使用 Sai 的匯入紀錄檔 col_0123.json。')
  expect(summary).not.toContain('這次匯入先停下')
  const rows = [...host.querySelectorAll('[data-testid="v85-lib-import-rows"] li')].map((li) => [li.querySelector('b')?.textContent, li.getAttribute('data-outcome')])
  expect(rows).toEqual([['c.md', 'busy'], ['a.md', 'added'], ['b.md', 'added']])
})

const busy: [number, unknown] = [503, { ok: false, error: 'collection_busy', file: 'col_0123.json' }]
it.each<[string, typeof answers]>([
  ['the inventory', { '/v1/collections/col_1/inventory': [busy] }],
  ['one file', { '/v1/attachments': [busy], '/v1/collections/col_1/inventory': [[409, { ok: false, error: 'collection_empty' }]] }],
])('names the import record another program holds when %s is refused', async (_, replies) => {
  const host = await importOne(replies)
  const text = host.querySelector('[data-testid="v85-lib-import-report"]')?.textContent ?? ''
  expect(text).toContain('另一個程式正在使用 Sai 的匯入紀錄檔 col_0123.json，所以這次匯入先停下。關掉那個程式，或等一下再匯入一次。')
  expect(text).not.toContain('collection_busy')
  expect(host.querySelector('[data-testid="v85-lib-import-rows"]'), 'one file, one message').toBeNull()
})

it('names every import record other programs hold, each once', async () => {
  const other: [number, unknown] = [503, { ok: false, error: 'collection_busy', file: 'col_4567.json' }]
  const some = await importOne({ '/v1/attachments': [[201, {}], busy, other, busy], '/v1/collections/col_1/inventory': [[200, { collection }]] }, ['a.md', 'b.md', 'c.md', 'd.md'])
  expect(some.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent)
    .toContain('沒有匯入的檔案：b.md、c.md、d.md。另一個程式正在使用 Sai 的匯入紀錄檔 col_0123.json、col_4567.json。')
  act(() => root!.unmount())
  const all = await importOne({ '/v1/attachments': [busy, other], '/v1/collections/col_1/inventory': [[409, { ok: false, error: 'collection_empty' }]] }, ['b.md', 'c.md'])
  expect(all.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent)
    .toContain('另一個程式正在使用 Sai 的匯入紀錄檔 col_0123.json、col_4567.json，所以這次匯入先停下。')
})
