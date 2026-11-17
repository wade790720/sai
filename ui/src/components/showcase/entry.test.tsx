/**
 * @vitest-environment happy-dom
 *
 * The component showcase exists only in developer mode: `npm run start:prd` (`--mode prd`) and a production
 * build have no page to open.
 */
import { act, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
  document.body.innerHTML = ''
})

describe('component showcase entry', () => {
  it.each([
    ['start:prd', () => { vi.stubEnv('MODE', 'prd') }],
    ['a production build', () => { vi.stubEnv('DEV', false) }],
  ])('%s has no showcase', async (_name, stub) => {
    stub()
    const { ComponentShowcase } = await import('./entry')
    expect(ComponentShowcase).toBeNull()
  })

  it('developer mode draws every component, and the switch changes the theme', async () => {
    await import('../../i18n')
    const { ComponentShowcase } = await import('./entry')
    expect(ComponentShowcase).not.toBeNull()
    const Page = ComponentShowcase!
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    // The page is a lazy chunk. In a full run its import can take seconds, so the test waits for the import itself,
    // not for a fixed time; the short loop after it only lets React draw the loaded page.
    await act(async () => {
      root.render(<Suspense fallback={null}><Page /></Suspense>)
      await import('./Showcase')
    })
    for (let i = 0; i < 20 && !host.querySelector('[data-testid=component-showcase]'); i++) await act(async () => { await new Promise((r) => setTimeout(r, 20)) })

    const page = host.querySelector<HTMLElement>('[data-testid=component-showcase]')!
    expect([...page.querySelectorAll('[data-component]')].map((s) => s.getAttribute('data-component'))).toEqual([
      'Switch', 'Button', 'IconButton', 'Link', 'Select', 'Menu', 'Checkbox', 'Input', 'Textarea', 'Badge',
      'Tabs', 'Card', 'Dialog', 'Tooltip', 'Toast', 'EmptyState', 'Spinner', 'Skeleton', 'ThoughtLine', 'HoldButton',
    ])
    expect(page.dataset.theme).toBe('dark')
    await act(async () => { page.querySelector<HTMLElement>('[data-testid=showcase-theme]')!.click() })
    expect(page.dataset.theme).toBe('light')
    await act(async () => root.unmount())
  }, 30_000)
})
