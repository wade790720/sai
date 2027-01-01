/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import '../../../i18n'
import type { LibraryContext } from './LibraryScreens'
import { RegionScreen } from './RegionScreen'

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)

let root: Root
let el: HTMLElement
let sent: { url: string; body: unknown }[] = []
let status = 200
beforeEach(() => {
  sent = []
  status = 200
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') sent.push({ url: String(url), body: JSON.parse(String(init.body)) })
    const code = init?.method === 'PATCH' ? status : 404
    return { ok: code === 200, status: code, json: async () => ({}) }
  }))
  el = document.createElement('div')
  document.body.append(el)
  root = createRoot(el)
})
afterEach(() => { act(() => root.unmount()); el.remove() })

const show = (nameFromPersonal?: boolean) => act(async () => {
  const refined = { done: 0, total: 0 }
  const ctx = {
    lib: {
      tree: { regions: [{ region: { id: 'dom_1', name: '發酵' }, count: 0, sourceIds: [], refined, nameFromPersonal }], unplaced: { count: 0, sourceIds: [], refined } },
      sources: [], essences: new Map(), source: () => undefined, refresh: vi.fn(), setEssence: vi.fn(),
    },
    atlas: new Set(),
  } as unknown as LibraryContext
  root.render(<RegionScreen placeKey="dom_1" ctx={ctx} />)
})
const at = <E extends HTMLElement>(id: string) => el.querySelector<E>(`[data-testid="${id}"]`)
const press = (id: string) => act(async () => { at(id)!.click() })

it('says beside the name that it comes from a Personal file, and the same name counts once the person saves it', async () => {
  await show(true)
  expect(el.querySelector('h1')?.textContent).toContain('發酵')
  expect(at('v85-rename-note')?.textContent).toContain('這個名稱可能來自一份現在屬於個人的檔案。')
  const changed = vi.fn()
  window.addEventListener('sai:library', changed)
  await press('v85-rename-now')
  await press('v85-rename-save')
  window.removeEventListener('sai:library', changed)
  expect(sent).toEqual([{ url: expect.stringContaining('dom_1'), body: { display_name: '發酵' } }])
  expect(changed).toHaveBeenCalledOnce()
  expect(at('v85-rename-input')).toBeNull()
})

it('keeps the form and says so when the name was not saved', async () => {
  await show(true)
  await press('v85-rename-now')
  status = 400
  await press('v85-rename-save')
  expect(at('v85-rename-input')).not.toBeNull()
  expect(el.querySelector('.lerr')?.textContent).toBe('名稱沒有改成。名稱不能空白，最多 40 字。')
})

it('has no such line for another region, and sends nothing for an unchanged name', async () => {
  await show()
  expect(at('v85-rename-note')).toBeNull()
  await press('v85-rename')
  await press('v85-rename-save')
  expect(sent).toEqual([])
})
