/**
 * @vitest-environment happy-dom
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
  localStorage.clear()
})

describe('the 「顯示 MOCK」 switch', () => {
  it('is off by default and remembers a developer turning it on', async () => {
    vi.stubEnv('DEV', true)
    const m = await import('./mock')
    expect(m.MOCK_AVAILABLE).toBe(true)
    expect(m.readShowMock()).toBe(false)
    m.saveShowMock(true)
    expect(m.readShowMock()).toBe(true)
    m.saveShowMock(false)
    expect(m.readShowMock()).toBe(false)
  })

  it('never shows demo content in a production build, whatever was saved', async () => {
    localStorage.setItem('sai.v84.showmock', 'on')
    vi.stubEnv('DEV', false)
    const m = await import('./mock')
    expect(m.MOCK_AVAILABLE).toBe(false)
    expect(m.readShowMock()).toBe(false)
  })
})
