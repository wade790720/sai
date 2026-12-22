/** @vitest-environment happy-dom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { runtimeLibraryRename, runtimeLibrarySources, runtimeRejectCandidate, runtimeUniverse } from './runtimeApi'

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

describe('a read after a write the caller made', () => {
  it.each([
    ['candidates', () => runtimeUniverse(), () => runtimeRejectCandidate('c1')],
    ['sources', () => runtimeLibrarySources(), () => runtimeLibraryRename('s1', 'after')],
  ] as const)('sends its own request for %s and never gets the answer of a read that started before the write', async (key, read, write) => {
    const answer = (id: string) => ({ ok: true, [key]: [{ id }] })
    let answerFirst: (body: unknown) => void = () => undefined
    const reads: string[] = []
    const fetch = vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === 'POST') return Promise.resolve(json({ ok: true }))
      reads.push(url)
      if (reads.length === 1) return new Promise((resolve) => { answerFirst = (body) => resolve(json(body)) })
      return Promise.resolve(json(answer('after')))
    })
    vi.stubGlobal('fetch', fetch)

    const before = read()
    await write()
    const after = read()
    answerFirst(answer('before'))

    expect(reads).toHaveLength(2)
    await expect(before).resolves.toMatchObject({ [key]: [{ id: 'before' }] })
    await expect(after).resolves.toMatchObject({ [key]: [{ id: 'after' }] })
  })
})
