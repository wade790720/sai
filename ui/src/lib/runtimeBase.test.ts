import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { getRuntimeApiBase, runtimeSandboxStatus, runtimeStatus, sandboxPort, setSandboxPort } from './runtimeApi'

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
    expect(getRuntimeApiBase()).toBe(PERSON)
  }
})

it('sends normal calls to the sandbox but launcher calls to the person runtime', async () => {
  vi.stubGlobal('localStorage', { getItem: () => '9001', setItem: () => undefined, removeItem: () => undefined })
  await runtimeStatus()
  await runtimeSandboxStatus()
  expect(urls).toEqual(['http://127.0.0.1:9001/v1/status', `${PERSON}/v1/sandbox/status`])
})

it('falls back to the person runtime when storage throws', () => {
  vi.stubGlobal('localStorage', { getItem: () => { throw new Error('blocked') } })
  expect(getRuntimeApiBase()).toBe(PERSON)
})
