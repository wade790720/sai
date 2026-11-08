/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DataVolumeSwitch } from './DataVolumeSwitch'

const LIST = { volumes: [['empty', '空'], ['3y', '3 年']], current: 'empty' }
const reply = (ok: boolean, body: unknown) => Promise.resolve({ ok, json: () => Promise.resolve(body) })

async function mount(fetchMock: ReturnType<typeof vi.fn>) {
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  await act(async () => { createRoot(host).render(<DataVolumeSwitch />) })
  await act(async () => { await Promise.resolve() })
  return host
}

afterEach(() => { vi.unstubAllGlobals(); document.body.innerHTML = '' })

describe('data volume switch', () => {
  it('renders nothing when the dev server refuses the route', async () => {
    const host = await mount(vi.fn(() => reply(false, { ok: false, disabled: true })))
    expect(host.innerHTML).toBe('')
  })

  it('marks the current volume and reloads the page after a switch', async () => {
    const reload = vi.fn()
    vi.stubGlobal('location', { reload })
    const fetchMock = vi.fn((url: string) => reply(true, url === '/__sai/volume' ? LIST : { ok: true }))
    const host = await mount(fetchMock)
    const buttons = host.querySelectorAll('button')
    expect(buttons[0].getAttribute('aria-pressed')).toBe('true')
    await act(async () => { buttons[1].click(); await Promise.resolve() })
    await act(async () => { await Promise.resolve() })
    expect(fetchMock).toHaveBeenCalledWith('/__sai/volume/3y', { method: 'POST' })
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('shows the reason and stays on the page when the switch fails', async () => {
    const reload = vi.fn()
    vi.stubGlobal('location', { reload })
    const fetchMock = vi.fn((url: string) => reply(true, url === '/__sai/volume' ? LIST : { ok: false, runtime: { detail: 'held' } }))
    const host = await mount(fetchMock)
    await act(async () => { host.querySelectorAll('button')[1].click(); await Promise.resolve() })
    await act(async () => { await Promise.resolve() })
    expect(host.querySelector('[role="alert"]')?.textContent).toBe('held')
    expect(reload).not.toHaveBeenCalled()
  })
})
