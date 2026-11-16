/**
 * @vitest-environment happy-dom
 *
 * Developer mode has one switch (DEV_MODE). `npm run start:prd` (`--mode prd`) and a production build turn it off;
 * then the docs entry and the editor setting are gone. fetch is stubbed; no model is called.
 */
import { act, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const json = (body: unknown) => ({ ok: true, status: 200, json: async () => body })

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
  document.body.innerHTML = ''
})

/** `prd` is how `npm run start:prd` runs vite; DEV false is a production build. */
const MODES = [
  ['start:prd', () => { vi.stubEnv('MODE', 'prd') }, false],
  ['a production build', () => { vi.stubEnv('DEV', false) }, false],
  ['start:dev', () => undefined, true],
] as const

async function draw(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => { root.render(<MemoryRouter><Suspense fallback={null}>{node}</Suspense></MemoryRouter>) })
  for (let i = 0; i < 10; i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
  return { host, unmount: () => act(() => root.unmount()) }
}

describe.each(MODES)('%s', (_name, stub, dev) => {
  it(`DEV_MODE is ${dev}`, async () => {
    stub()
    const { DEV_MODE } = await import('./devMode')
    expect(DEV_MODE).toBe(dev)
  })

  it(`settings ${dev ? 'shows' : 'has no'} editor setting`, async () => {
    stub()
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/providers')) return json({ active: null, next_route: null, fallback_order: [], unavailable_routes: 0, providers: [] })
      if (url.includes('gdrive')) return json({ connected: false, configured: false, picker_configured: false, imports: [] })
      return json({})
    }))
    await import('../i18n')
    const { SettingsView } = await import('../features/sai-home/settings/SettingsView')
    const { host, unmount } = await draw(<SettingsView onReplayFirstRun={() => undefined} />)
    expect(host.querySelector('#sn-set-dev') !== null).toBe(dev)
    await unmount()
  }, 30_000)

  it(`search ${dev ? 'lists' : 'does not list'} the docs page`, async () => {
    stub()
    vi.stubGlobal('fetch', vi.fn(async () => json({ ok: true, candidates: [], threads: [], excerpts: [] })))
    const { default: i18n } = await import('../i18n')
    const { GlobalSearchDialog } = await import('../features/search/GlobalSearchDialog')
    const { host, unmount } = await draw(<GlobalSearchDialog onClose={() => undefined} />)
    const docs = i18n.t('saiShell:nav.docs')
    const labels = [...host.querySelectorAll('[role="option"] button')].map((b) => b.getAttribute('aria-label') ?? '')
    expect(labels.length).toBeGreaterThan(0)
    expect(labels.some((l) => l.endsWith(` · ${docs}`))).toBe(dev)
    await unmount()
  }, 30_000)
})
