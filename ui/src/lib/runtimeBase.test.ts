import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const urls: string[] = []

beforeEach(() => {
  urls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (url: string) => { urls.push(url); return new Response('{"ok":true}') }))
})
afterEach(() => vi.unstubAllGlobals())

it('accepts a same-origin base such as /api/ and strips the trailing slash', async () => {
  vi.resetModules()
  vi.stubEnv('VITE_SAI_API', '/api/')
  try {
    const mod = await import('./runtimeApi')
    expect(mod.getRuntimeApiBase()).toBe('/api')
    expect(mod.isRuntimeApiConfigured()).toBe(true)
    await mod.runtimeStatus()
    expect(urls).toEqual(['/api/v1/status'])
  } finally {
    vi.unstubAllEnvs()
    vi.resetModules()
  }
})

it('uses the page origin in production', async () => {
  vi.resetModules()
  vi.stubEnv('DEV', false)
  vi.stubEnv('VITE_SAI_API', '')
  vi.stubGlobal('window', { location: { origin: 'http://localhost:19327' } })
  try {
    const mod = await import('./runtimeApi')
    expect(mod.getRuntimeApiBase()).toBe('http://localhost:19327')
    expect(mod.isRuntimeApiConfigured()).toBe(true)
    await mod.runtimeStatus()
    expect(urls).toEqual(['http://localhost:19327/v1/status'])
  } finally {
    vi.unstubAllEnvs()
    vi.resetModules()
  }
})

it('retains the Vite development runtime default', async () => {
  vi.resetModules()
  vi.stubEnv('DEV', true)
  vi.stubEnv('VITE_SAI_API', '')
  try {
    const mod = await import('./runtimeApi')
    expect(mod.getRuntimeApiBase()).toBe('http://127.0.0.1:8787')
  } finally {
    vi.unstubAllEnvs()
    vi.resetModules()
  }
})
