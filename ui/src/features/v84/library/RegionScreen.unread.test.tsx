/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { RegionScreen } from './RegionScreen'
import type { LibraryContext } from './LibraryScreens'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => vi.unstubAllGlobals())

const refined = { done: 0, total: 0 }
const context = (unreadFiles?: string[]) => ({
  lib: {
    tree: { regions: [{ region: { id: 'dom_1', name: '發酵' }, count: 0, sourceIds: [], refined }], unplaced: { count: 0, sourceIds: [], refined }, unreadFiles },
    sources: [], essences: new Map(), source: () => undefined, refresh: vi.fn(), setEssence: vi.fn(),
  },
  atlas: new Set(),
}) as unknown as LibraryContext

it('reads the claims again when an import record can be read again', async () => {
  let hidden = 1
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const claims = String(url).includes('/v1/claims?')
    return { ok: claims, status: claims ? 200 : 404, json: async () => ({ claims: [], integrity: null, hidden }) }
  }))
  const el = document.createElement('div')
  const root = createRoot(el)
  const show = (unread?: string[]) => act(async () => {
    root.render(<RegionScreen placeKey="dom_1" ctx={context(unread)} />)
    await new Promise((r) => setTimeout(r, 0))
  })
  const alert = () => el.querySelector('[data-testid="v85-claims"] [role="alert"]')
  await show(['col_1.json'])
  expect(alert()?.textContent).toContain('這一區有 1 條主張')
  hidden = 0
  await show()
  expect(alert()).toBeNull()
  act(() => root.unmount())
})
