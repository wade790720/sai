/**
 * @vitest-environment happy-dom
 */
import { MotionGlobalConfig } from 'framer-motion'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { ToastProvider } from '../../../components/Toast'
import type { StreamMessage } from '../../home/types'
import { HighlightProvider } from '../highlight/HighlightStore'
import { UsedLine } from './UsedLine'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
// happy-dom rejects a cancelled exit animation as an unhandled error.
MotionGlobalConfig.skipAnimations = true

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('../../../lib/runtimeApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/runtimeApi')>()),
  runtimeHighlights: vi.fn(async () => []),
  runtimeUniverse: vi.fn(async () => ({ domains: [], concepts: [] })),
  runtimeWorldGraph: vi.fn(async () => null),
  runtimeRunOutcome: vi.fn(() => new Promise(() => undefined)),
  runtimeRunSummary: vi.fn(() => new Promise(() => undefined)),
}))

const msg = (id: string) => ({ id, role: 'ASSISTANT', content: 'x', run_id: `run-${id}`, metadata: {} }) as unknown as StreamMessage

it('Escape closes the detail panel of its own answer only', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(
      <MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}>
        <UsedLine message={msg('a')} />
        <UsedLine message={msg('b')} />
      </HighlightProvider></ToastProvider></MemoryRouter>,
    )
  })
  const toggles = () => [...host.querySelectorAll<HTMLElement>('[aria-expanded]')].filter((el) => el.textContent?.includes('used.'))
  await act(async () => { toggles().forEach((el) => el.click()) })
  expect(toggles().map((el) => el.getAttribute('aria-expanded'))).toEqual(['true', 'true'])

  await act(async () => { toggles()[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(toggles().map((el) => el.getAttribute('aria-expanded'))).toEqual(['false', 'true'])
  act(() => root.unmount())
  host.remove()
})

it('a mouse-opened panel takes focus, so Escape closes it even when the click left the toggle unfocused', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<MemoryRouter><ToastProvider><HighlightProvider openThread={async () => true}><UsedLine message={msg('a')} /></HighlightProvider></ToastProvider></MemoryRouter>)
  })
  const toggle = host.querySelector<HTMLElement>('[data-why-toggle]')!
  // Safari: the click opens the panel but leaves focus on body.
  await act(async () => { toggle.click(); toggle.blur() })
  const panel = host.querySelector<HTMLElement>('.sai-why__body')!
  expect(document.activeElement).toBe(panel)

  await act(async () => { panel.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(toggle)
  act(() => root.unmount())
  host.remove()
})
