/**
 * @vitest-environment happy-dom
 *
 * The star map's 你 side reads only GET /v1/claims with a personal_context scope, one category at a time, and
 * keeps each claim's layer. A rejected or put-away claim never becomes a node, whatever the runtime sends.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { loadYouClaims } from './claims'

afterEach(() => { vi.unstubAllGlobals() })

const BY_CATEGORY: Record<string, { id: string; version: number; text: string; status: string; at: string }[]> = {
  VALUE: [{ id: 'ctx_v', version: 1, text: '資料不要外流', status: 'confirmed', at: '2026-11-01T00:00:00Z' }],
  GOAL: [
    { id: 'ctx_g', version: 1, text: '跑完半馬', status: 'candidate', at: '2026-11-02T00:00:00Z' },
    { id: 'ctx_r', version: 2, text: '學日語', status: 'rejected', at: '2026-11-03T00:00:00Z' },
  ],
  PROFILE: [{ id: 'ctx_a', version: 1, text: '住在台北', status: 'archived', at: '2026-11-04T00:00:00Z' }],
  LANGUAGE: [{ id: 'ctx_l', version: 1, text: '用繁體中文', status: 'confirmed', at: '2026-11-05T00:00:00Z' }],
}

describe('loadYouClaims', () => {
  it('reads each category through the claim contract and keeps only candidates and confirmed claims', async () => {
    const urls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      urls.push(url)
      const scope = new URL(url, 'http://x').searchParams.get('scope')!
      const claims = BY_CATEGORY[scope.split(':')[1]] ?? []
      return new Response(JSON.stringify({ ok: true, claims, count: claims.length }), { status: 200, headers: { 'content-type': 'application/json' } })
    }))
    const you = await loadYouClaims()
    expect(you).toEqual([
      { id: 'ctx_v', text: '資料不要外流', status: 'confirmed', layer: 'self', at: '2026-11-01T00:00:00Z' },
      { id: 'ctx_g', text: '跑完半馬', status: 'candidate', layer: 'goal', at: '2026-11-02T00:00:00Z' },
      { id: 'ctx_l', text: '用繁體中文', status: 'confirmed', layer: 'other', at: '2026-11-05T00:00:00Z' },
    ])
    expect(urls.every((u) => /\/v1\/claims\?scope=personal_context%3A[A-Z]+$/.test(u))).toBe(true)
    expect(urls.some((u) => u.includes('/v1/self/document'))).toBe(false)
  })

  const respond = (fail: (scope: string) => boolean) => vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const scope = new URL(url, 'http://x').searchParams.get('scope')!
    if (fail(scope)) return new Response(JSON.stringify({ ok: false, error: 'boom' }), { status: 500, headers: { 'content-type': 'application/json' } })
    const claims = BY_CATEGORY[scope.split(':')[1]] ?? []
    return new Response(JSON.stringify({ ok: true, claims, count: claims.length }), { status: 200, headers: { 'content-type': 'application/json' } })
  }))

  it('draws what loaded when one category fails', async () => {
    respond((scope) => scope.endsWith(':GOAL'))
    const you = await loadYouClaims()
    expect(you.map((c) => c.id)).toEqual(['ctx_v', 'ctx_l'])
  })

  it('rejects only when every category fails', async () => {
    respond(() => true)
    await expect(loadYouClaims()).rejects.toBeDefined()
  })
})
