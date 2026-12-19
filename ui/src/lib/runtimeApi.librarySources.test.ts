/** @vitest-environment happy-dom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { runtimeLibrarySources, runtimeRejectCandidate, runtimeUniverse } from './runtimeApi'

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

describe('a read after a write the caller made', () => {
  it('sends its own request and never gets the answer of a read that started before the write', async () => {
    let answerFirst: (body: unknown) => void = () => undefined
    const reads: string[] = []
    const fetch = vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return Promise.resolve(json({ ok: true, candidate: { id: 'c1' } }))
      reads.push(url)
      if (reads.length === 1) return new Promise((resolve) => { answerFirst = (body) => resolve(json(body)) })
      return Promise.resolve(json({ ok: true, candidates: [{ id: 'after' }] }))
    })
    vi.stubGlobal('fetch', fetch)

    const before = runtimeUniverse()
    await runtimeRejectCandidate('c1')
    const after = runtimeUniverse()
    answerFirst({ ok: true, candidates: [{ id: 'before' }] })

    expect(reads).toHaveLength(2)
    await expect(before).resolves.toMatchObject({ candidates: [{ id: 'before' }] })
    await expect(after).resolves.toMatchObject({ candidates: [{ id: 'after' }] })
  })
})
