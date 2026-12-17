/** @vitest-environment happy-dom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { runtimeLibrarySources } from './runtimeApi'

const json = (body: unknown) => ({
  ok: true,
  status: 200,
  headers: new Headers({ 'content-type': 'application/json' }),
  json: async () => body,
  text: async () => JSON.stringify(body),
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('runtimeLibrarySources', () => {
  it('sends one request for overlapping reads of the same list, and a new one after it settles', async () => {
    const fetch = vi.fn(async () => json({ sources: [] }))
    vi.stubGlobal('fetch', fetch)

    const [a, b] = await Promise.all([runtimeLibrarySources(), runtimeLibrarySources()])
    expect(a).toBe(b)
    expect(fetch).toHaveBeenCalledTimes(1)

    await runtimeLibrarySources()
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('keeps different queries apart', async () => {
    const fetch = vi.fn(async () => json({ sources: [] }))
    vi.stubGlobal('fetch', fetch)

    await Promise.all([runtimeLibrarySources(), runtimeLibrarySources({ q: 'iron' })])
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('lets the next read retry after a failed one', async () => {
    const fetch = vi.fn()
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockImplementation(async () => json({ sources: [] }))
    vi.stubGlobal('fetch', fetch)

    await expect(runtimeLibrarySources()).rejects.toThrow()
    await expect(runtimeLibrarySources()).resolves.toEqual({ sources: [], search: null })
  })
})
