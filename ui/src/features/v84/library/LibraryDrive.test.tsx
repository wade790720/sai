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

it.each([
  ['zh-TW', '匯入完成：新增 0 份原件，更新 1 份原件，1 份已在檔案庫，0 份沒有匯入。', '已存新版本，仍然停用。要再使用，請打開它，按「重新啟用」。 打開'],
  ['en', 'Import finished: 0 new originals, 1 originals updated, 1 already in the archive, 0 not imported.', 'Saved as a new version, still turned off. To use it again, open it and press Turn on again. Open'],
] as const)('says that a changed file that is off was saved as a new version (%s)', async (locale, summary, row) => {
  const off = { ...DONE, state: 'off', active: false, revision_of: 'source.ingest.run_1' }
  const host = await draw({}, {
    changed: [200, { ok: true, import: { ...off, status: 'STAGED', run_id: 'run_2' } }],
    same: [200, { ok: true, import: { ...off, run_id: 'run_2' } }],
  })
  await pick(host, ['changed', 'same'])
  await act(async () => { await setAppLocale(locale) })
  expect(host.querySelector('[data-testid="v85-lib-import-summary"]')?.textContent).toBe(summary)
  expect([...host.querySelectorAll('li')].map((li) => li.getAttribute('data-outcome'))).toEqual(['off_revised', 'off'])
  expect(host.querySelector('li')?.textContent).toBe(`changed.pdf ${row}`)
})

it.each([
  ['zh-TW', '已存新版本，但沒有使用，因為內容和你停用的另一份檔案相同。要使用，請打開它，按「重新啟用」。 打開'],
  ['en', 'Saved as a new version, but not used, because another file with the same content is turned off. To use it, open it and press Turn on again. Open'],
] as const)('never says that a file nobody turned off is still off (%s)', async (locale, row) => {
  const off = { ...DONE, state: 'off', active: false, status: 'STAGED', revision_of: 'source.ingest.run_1', same_as_off: true }
  const host = await draw({}, { changed: [200, { ok: true, import: off }], new: [200, { ok: true, import: { ...off, revision_of: null } }] })
  await pick(host, ['changed', 'new'])
  await act(async () => { await setAppLocale(locale) })
  expect([...host.querySelectorAll('li')].map((li) => li.getAttribute('data-outcome'))).toEqual(['off_same', 'off'])
  expect(host.querySelector('li')?.textContent).toBe(`changed.pdf ${row}`)
})

it('says what to do about a file Google Drive did not hand over, never a code', async () => {
  const again = '沒有匯入。請確認網路，等一下再從 Google Drive 挑選一次。'
  const said: Record<string, [number, string]> = {
    trashed: [400, '在 Google Drive 的垃圾桶裡。請先到 Google Drive 還原，再挑選一次。'],
    not_found: [404, 'Google Drive 沒有讓 Sai 讀這份檔案。請確認檔案還在，而且你有下載權限，再挑選一次。'],
    forbidden: [403, 'Google Drive 沒有讓 Sai 讀這份檔案。請確認檔案還在，而且你有下載權限，再挑選一次。'],
    unsupported_type: [400, '格式不支援。從 Google Drive 可以匯入 Google 文件、PDF、Markdown 和純文字檔。'],
    collection_busy: [409, '沒有匯入，因為匯入紀錄檔正被另一個程式使用。'],
    certificate_file: [502, '沒有匯入，因為 Sai 讀不到這台電腦設定的憑證檔。請修好那個檔案，再挑選一次；如果改了憑證檔的設定，請先重新啟動 Sai。'],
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

it.each([
  ['zh-TW', '沒有匯入，因為讀這份 PDF 的時間超過上限。請分成較小的檔案再匯入。', '沒有匯入，因為這份 PDF 的文字太多，或讀它要用的記憶體超過上限。請分成較小的檔案再匯入。', '沒有匯入，因為讀 PDF 的程式停止了。請再匯入一次；如果還是一樣，請重新啟動 Sai。'],
  ['en', 'Not imported, because reading this PDF took longer than the time limit. Split it into smaller files and import again.', 'Not imported, because this PDF has too much text or needs more memory than the limit. Split it into smaller files and import again.', 'Not imported, because the program that reads PDFs stopped. Import it again; if that does not help, restart Sai.'],
] as const)('says why a PDF was not read to its end (%s)', async (locale, ...said) => {
  const codes = ['pdf_timeout', 'pdf_too_complex', 'pdf_worker_failed']
  const host = await draw({}, Object.fromEntries(codes.map((error) => [error, [400, { ok: false, error }]])))
  await pick(host, codes)
  await act(async () => { await setAppLocale(locale) })
  expect([...host.querySelectorAll('li')].map((li) => li.textContent)).toEqual(said.map((text, i) => `${codes[i]}.pdf ${text}`))
})

it('says that the certificate file cannot be read when the picker does not open', async () => {
  const host = await draw({}, {}, [502, { ok: false, error: 'certificate_file' }])
  await act(async () => { button(host)!.click() })
  await settle()
  expect(host.textContent).toContain('Google Drive 沒有打開，因為 Sai 讀不到這台電腦設定的憑證檔。')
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
