/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
import { useCollectionImport } from '../../sai-home/collection/useCollectionImport'
import { driveArrival } from '../../sai-home/settings/driveArrival'
import { openPicker } from './drivePicker'
import { DriveButton, ImportReport, ImportZone } from './LibraryImport'

// Google's own script; the test hands back the picked files.
vi.mock('./drivePicker', () => ({ loadPicker: async () => ({}), openPicker: vi.fn() }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SET_UP = { ok: true, configured: true, picker_configured: true, connected: true }
const SESSION = { ok: true, oauth_token: 't', developer_key: 'k', app_id: 'a', consent: 'grant_1' }
const DONE = { run_id: 'run_1', status: 'UNCHANGED', state: 'active', active: true, activated: false }
let root: Root | null = null

const Screen = () => <ImportZone imp={useCollectionImport()}><DriveButton /><ImportReport /></ImportZone>
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)) })

/** `files` maps a Drive id to the answer of its import: [HTTP status, body]. */
async function draw(status: object, files: Record<string, [number, object]> = {}, picker: [number, object] = [200, SESSION]) {
  await setAppLocale('zh-TW')
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const [code, body] = url.endsWith('/gdrive/status') ? [200, { ...SET_UP, ...status }]
      : url.endsWith('/gdrive/picker') ? picker : files[JSON.parse(String(init?.body)).file_id]
    return { ok: code < 400, status: code, json: async () => body }
  }))
  const host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  await act(async () => { root!.render(<Screen />) })
  await settle()
  return host
}
const button = (host: HTMLElement) => host.querySelector<HTMLElement>('[data-testid="v85-lib-drive"]')
async function pick(host: HTMLElement, ids: string[]) {
  vi.mocked(openPicker).mockImplementationOnce((_ns, _session, onPicked) => onPicked(ids.map((id) => ({ id, name: `${id}.pdf` }))))
  await act(async () => { button(host)!.click() })
  await settle()
}

afterEach(() => {
  act(() => root?.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

it('picks files from Google Drive and says how each went', async () => {
  const host = await draw({}, {
    new: [200, { ok: true, import: { ...DONE, status: 'STAGED', activated: true, run_id: 'run_new' } }],
    same: [200, { ok: true, import: DONE }],
    late: [200, { ok: true, import: { ...DONE, activated: true, run_id: 'run_late' } }],
    off: [200, { ok: true, import: { ...DONE, state: 'off', active: false, run_id: 'run_off' } }],
    mine: [200, { ok: true, import: { ...DONE, state: 'personal', active: false } }],
    gone: [200, { ok: true, import: { ...DONE, state: 'deleted', active: false } }],
    big: [413, { ok: false, error: 'too_large' }],
    scan: [400, { ok: false, error: 'pdf_no_text' }],
    cut: [409, { ok: false, error: 'not_connected' }],
  })
  expect(button(host)?.textContent).toBe('從 Google Drive 挑選')
  await pick(host, ['same'])
  expect(host.querySelector('[role="status"]')?.textContent, 'one file, one sentence').toBe('same.pdf 已經在檔案庫，沒有再存一份。 打開')
  expect(host.querySelector('li [data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.run_1')
  await pick(host, ['new', 'same', 'late', 'off', 'mine', 'gone', 'big', 'scan', 'cut'])
  expect(host.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent).toBe('匯入完成：新增 2 份原件，2 份已在檔案庫，4 份沒有匯入。')
  expect([...host.querySelectorAll('li')].map((li) => [li.getAttribute('data-outcome'), li.textContent])).toEqual([
    ['added', 'new.pdf 已放進檔案庫，在「未歸屬」。 打開'],
    ['duplicate', 'same.pdf 已經在檔案庫，沒有再存一份。 打開'],
    ['added', 'late.pdf 已放進檔案庫，在「未歸屬」。 打開'],
    ['off', 'off.pdf 已經在檔案庫，目前是停用的。要再使用，請打開它，按「重新啟用」。 打開'],
    ['personal', 'mine.pdf 已確認為個人參考，不放進檔案庫。'],
    ['deleted', 'gone.pdf 你在檔案庫刪除過這份檔案，所以沒有再加入。'],
    ['too_large', 'big.pdf 檔案太大，一份最多 10 MB，請分成較小的檔案再匯入。'],
    ['unreadable', 'scan.pdf 讀不出文字，請確認檔案沒有損壞或加密，或另存成 PDF 或純文字檔再匯入。'],
    ['drive_gone', 'cut.pdf 沒有匯入，因為 Google Drive 已經斷線，請到「設定」重新連線。'],
  ])
  expect(host.querySelector('[data-outcome="off"] [data-go]')?.getAttribute('data-go')).toBe('src:source.ingest.run_off')
})

it('sends every picked file with the consent of the pick, so one that waits for the others keeps it', async () => {
  const host = await draw({}, { first: [413, { ok: false, error: 'too_large' }], second: [200, { ok: true, import: DONE }] })
  await pick(host, ['first', 'second'])
  const sent = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/gdrive/import')).map(([, init]) => JSON.parse(String(init?.body)))
  expect(sent).toEqual([{ file_id: 'first', consent: 'grant_1' }, { file_id: 'second', consent: 'grant_1' }])
})

it('says what to do about a file Google Drive did not hand over, never a code', async () => {
  const again = '沒有匯入。請確認網路，等一下再從 Google Drive 挑選一次。'
  const said: Record<string, [number, string]> = {
    trashed: [400, '在 Google Drive 的垃圾桶裡。請先到 Google Drive 還原，再挑選一次。'],
    not_found: [404, 'Google Drive 沒有讓 Sai 讀這份檔案。請確認檔案還在，而且你有下載權限，再挑選一次。'],
    forbidden: [403, 'Google Drive 沒有讓 Sai 讀這份檔案。請確認檔案還在，而且你有下載權限，再挑選一次。'],
    unsupported_type: [400, '格式不支援。從 Google Drive 可以匯入 Google 文件、PDF、Markdown 和純文字檔。'],
    collection_busy: [409, '沒有匯入，因為匯入紀錄檔正被另一個程式使用。'],
    rate_limited: [429, again], transport: [502, again], drive_error: [502, again], ingestion_failed: [400, again], anything_new: [500, again],
  }
  const host = await draw({}, {
    ...Object.fromEntries(Object.entries(said).map(([error, [code]]) => [error, [code, { ok: false, error }]])),
    waiting: [200, { ok: true, import: { ...DONE, state: 'staged', active: false } }],
  })
  await pick(host, [...Object.keys(said), 'waiting'])
  expect([...host.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
    ...Object.entries(said).map(([name, [, text]]) => `${name}.pdf ${text}`), `waiting.pdf ${again}`,
  ])
})

it('leads to the Google Drive part of Settings while Google Drive is not connected', async () => {
  const host = await draw({ connected: false })
  expect([button(host)?.textContent, button(host)?.getAttribute('data-go')]).toEqual(['連線 Google Drive', 'doc:settings'])
  expect(driveArrival.wanted()).toBe(false)
  await act(async () => { button(host)!.click() })
  expect(driveArrival.wanted()).toBe(true)
  driveArrival.shown()
})

it('shows nothing where Google Drive is not set up', async () => {
  expect(button(await draw({ configured: false, connected: false }))).toBeNull()
})

it('says that Google Drive did not open', async () => {
  const host = await draw({}, {}, [502, { ok: false, error: 'transport' }])
  await act(async () => { button(host)!.click() })
  await settle()
  expect(host.querySelector('[data-testid="v85-lib-import-drop-note"]')?.textContent).toBe('Google Drive 沒有打開。請再試一次。')
})
