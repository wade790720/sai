import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { modeKey, sandboxPort, setSandboxPort } from '../../../lib/runtimeApi'
import { confirmSandboxOnStart, sandboxMatches } from './mode'

const store = new Map<string, string>()
let person: object = {}
let identity: object = {}

beforeEach(() => {
  store.clear()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, String(v)),
    removeItem: (k: string) => void store.delete(k),
  })
  setSandboxPort(null)
  person = { running: true, port: 8788, seeded_at: null, instance_id: 'abc123' }
  identity = { ok: true, sandbox: true, workspace_id: 'workspace.sandbox', instance_id: 'abc123' }
  vi.stubGlobal('fetch', vi.fn(async (url: string) =>
    new Response(JSON.stringify(url.endsWith('/v1/sandbox/identity') ? identity : person))))
})
afterEach(() => vi.unstubAllGlobals())

it('keeps per-person UI state apart in sandbox mode', () => {
  expect(modeKey('sai.lastThreadId')).toBe('sai.lastThreadId')
  setSandboxPort(8788)
  expect(modeKey('sai.lastThreadId')).toBe('sai.sandbox:sai.lastThreadId')
  expect(modeKey('sai.visionConsent.v1')).not.toBe('sai.visionConsent.v1')
})

it('accepts the sandbox only when its identity matches the person runtime status', async () => {
  const status = { running: true, port: 8788, seeded_at: null, instance_id: 'abc123' }
  expect(await sandboxMatches(8788, status)).toBe(true)
  expect(await sandboxMatches(8789, status)).toBe(false)
  expect(await sandboxMatches(8788, { ...status, instance_id: null })).toBe(false)
  expect(await sandboxMatches(8788, { ...status, running: false })).toBe(false)
  for (const bad of [{ instance_id: 'other' }, { sandbox: false }, { workspace_id: 'workspace.default' }]) {
    identity = { ok: true, sandbox: true, workspace_id: 'workspace.sandbox', instance_id: 'abc123', ...bad }
    expect(await sandboxMatches(8788, status)).toBe(false)
  }
})

it('drops sandbox mode on start when the port answers as something else', async () => {
  setSandboxPort(8788)
  expect(await confirmSandboxOnStart()).toBe(true)
  expect(sandboxPort()).toBe(8788)
  identity = { error: 'not_found' } // another program on the port
  expect(await confirmSandboxOnStart()).toBe(false)
  expect(sandboxPort()).toBeNull()
})

it('drops sandbox mode on start when the person runtime says it is not running', async () => {
  setSandboxPort(8788)
  person = { running: false, port: 8788, seeded_at: null, instance_id: null }
  expect(await confirmSandboxOnStart()).toBe(false)
  expect(sandboxPort()).toBeNull()
})

it('does nothing outside sandbox mode', async () => {
  expect(await confirmSandboxOnStart()).toBe(true)
  expect(fetch).not.toHaveBeenCalled()
})
