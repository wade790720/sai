import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { getRuntimeApiBase, readSandboxPort, runtimeSandboxStatus, runtimeStatus, sandboxChangedElsewhere, sandboxPort, setSandboxPort } from './runtimeApi'

const store = new Map<string, string>()
const memory = {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, String(v)),
  removeItem: (k: string) => void store.delete(k),
}

const PERSON = getRuntimeApiBase()
const urls: string[] = []

beforeEach(() => {
  store.clear()
  urls.length = 0
  vi.stubGlobal('localStorage', memory)
  setSandboxPort(null)
  vi.stubGlobal('fetch', vi.fn(async (url: string) => { urls.push(url); return new Response('{"ok":true,"running":true,"port":8788}') }))
})
afterEach(() => vi.unstubAllGlobals())

it('uses the person runtime when sandbox mode is off', () => {
  expect(sandboxPort()).toBeNull()
  expect(PERSON).not.toContain(':8788')
})

it('uses the sandbox port from storage while sandbox mode is on, and goes back on exit', () => {
  setSandboxPort(8788)
  expect(sandboxPort()).toBe(8788)
  expect(getRuntimeApiBase()).toBe('http://127.0.0.1:8788')
  setSandboxPort(null)
  expect(getRuntimeApiBase()).toBe(PERSON)
})

it('ignores a stored value that is not a port', () => {
  for (const bad of ['abc', '0', '70000', '87.5', '']) {
    store.set('sai.sandbox', bad)
    expect(readSandboxPort(memory)).toBeNull()
  }
  expect(readSandboxPort(undefined)).toBeNull()
  expect(readSandboxPort({ getItem: () => { throw new Error('blocked') } })).toBeNull()
})

it('keeps the mode of the page load when another tab changes storage', () => {
  store.set('sai.sandbox', '8788') // another tab entered the sandbox
  expect(sandboxPort()).toBeNull()
  expect(getRuntimeApiBase()).toBe(PERSON)
  expect(sandboxChangedElsewhere('sai.sandbox', memory)).toBe(true)
  expect(sandboxChangedElsewhere(null, memory)).toBe(true) // storage.clear()
  expect(sandboxChangedElsewhere('sai.lastThreadId', memory)).toBe(false)
  setSandboxPort(8788)
  store.delete('sai.sandbox') // another tab left the sandbox
  expect(getRuntimeApiBase()).toBe('http://127.0.0.1:8788')
  expect(sandboxChangedElsewhere('sai.sandbox', memory)).toBe(true)
  store.set('sai.sandbox', '8788')
  expect(sandboxChangedElsewhere('sai.sandbox', memory)).toBe(false)
})

it('sends normal calls to the sandbox but launcher calls to the person runtime', async () => {
  setSandboxPort(9001)
  await runtimeStatus()
  await runtimeSandboxStatus()
  expect(urls).toEqual(['http://127.0.0.1:9001/v1/status', `${PERSON}/v1/sandbox/status`])
})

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

it('stays on the person runtime when storage blocks the switch', () => {
  vi.stubGlobal('localStorage', { setItem: () => { throw new Error('blocked') } })
  setSandboxPort(8788)
  expect(getRuntimeApiBase()).toBe(PERSON)
})


it('uses the page origin in production while retaining sandbox and owner launcher routing', async () => {
  vi.resetModules()
  vi.stubEnv('DEV', false)
  vi.stubEnv('VITE_SAI_API', '')
  vi.stubGlobal('window', { location: { origin: 'http://localhost:19327' } })
  try {
    const mod = await import('./runtimeApi')
    expect(mod.getRuntimeApiBase()).toBe('http://localhost:19327')
    expect(mod.isRuntimeApiConfigured()).toBe(true)
    mod.setSandboxPort(19328)
    await mod.runtimeStatus()
    await mod.runtimeSandboxStatus()
    expect(urls).toEqual(['http://127.0.0.1:19328/v1/status', 'http://localhost:19327/v1/sandbox/status'])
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
