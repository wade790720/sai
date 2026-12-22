/**
 * @vitest-environment happy-dom
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAppLocale } from '../../../i18n'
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

const emptyDoc = { sections: [], changes: [], route: null }

function stubFetch(opts: {
  fail?: (scope: string) => boolean
  failDoc?: boolean
  extra?: Record<string, { id: string; version: number; text: string; status: string; at: string }[]>
  doc?: unknown
} = {}) {
  const categories = { ...BY_CATEGORY, ...opts.extra }
  return vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/v1/self/document')) {
      if (opts.failDoc) return new Response(JSON.stringify({ ok: false, error: 'boom' }), { status: 500, headers: { 'content-type': 'application/json' } })
      return new Response(JSON.stringify({ ok: true, document: opts.doc ?? emptyDoc }), { status: 200, headers: { 'content-type': 'application/json' } })
    }
    const scope = new URL(url, 'http://x').searchParams.get('scope')!
    if (opts.fail?.(scope)) return new Response(JSON.stringify({ ok: false, error: 'boom' }), { status: 500, headers: { 'content-type': 'application/json' } })
    const claims = categories[scope.split(':')[1]] ?? []
    return new Response(JSON.stringify({ ok: true, claims, count: claims.length }), { status: 200, headers: { 'content-type': 'application/json' } })
  }))
}

describe('loadYouClaims', () => {
  it('reads each category through the claim contract and keeps only candidates and confirmed claims', async () => {
    const urls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      urls.push(url)
      if (url.includes('/v1/self/document')) {
        return new Response(JSON.stringify({ ok: true, document: emptyDoc }), { status: 200, headers: { 'content-type': 'application/json' } })
      }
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
    expect(urls.filter((u) => /\/v1\/claims\?scope=personal_context%3A[A-Z]+$/.test(u))).toHaveLength(8)
    expect(urls.some((u) => u.includes('/v1/self/document'))).toBe(true)
  })

  it('maps an imported style image to the same title and source line the preference card shows', async () => {
    await setAppLocale('zh-TW')
    const path = '喜歡的貼文風格/s1.jpg'
    const stored = `風格參考圖（style reference image）：${path}`
    stubFetch({
      extra: {
        PREFERENCE: [{ id: 'ctx_s', version: 1, text: stored, status: 'confirmed', at: '2026-11-06T00:00:00Z' }],
      },
      doc: {
        sections: [{
          category: 'PREFERENCE', narrative: null, candidates: [],
          confirmed: [{
            id: 'item_s', claim: { id: 'ctx_s', version: 1 }, content: stored, title: 's1.jpg',
            metadata: { source: 'collection_intake', collection_id: 'col_ab', collection_path: path },
          }],
        }],
        changes: [],
        route: null,
      },
    })
    const you = await loadYouClaims()
    const style = you.find((c) => c.id === 'ctx_s')
    expect(style).toEqual({
      id: 'ctx_s',
      text: '風格參考圖 · 喜歡的貼文風格',
      tip: '風格參考圖 · 喜歡的貼文風格 · 匯入自「喜歡的貼文風格」資料夾',
      status: 'confirmed',
      layer: 'self',
      at: '2026-11-06T00:00:00Z',
    })
    expect(style?.text).not.toContain('style reference image')
    expect(style?.text).not.toContain('s1.jpg')
  })

  it('keeps raw claim text when the self document cannot be read', async () => {
    const path = '喜歡的貼文風格/s1.jpg'
    const stored = `風格參考圖（style reference image）：${path}`
    stubFetch({
      failDoc: true,
      extra: {
        PREFERENCE: [{ id: 'ctx_s', version: 1, text: stored, status: 'confirmed', at: '2026-11-06T00:00:00Z' }],
      },
    })
    const you = await loadYouClaims()
    expect(you.find((c) => c.id === 'ctx_s')).toEqual({
      id: 'ctx_s', text: stored, status: 'confirmed', layer: 'self', at: '2026-11-06T00:00:00Z',
    })
  })

  it('draws what loaded when one category fails', async () => {
    stubFetch({ fail: (scope) => scope.endsWith(':GOAL') })
    const you = await loadYouClaims()
    expect(you.map((c) => c.id)).toEqual(['ctx_v', 'ctx_l'])
  })

  it('rejects only when every category fails', async () => {
    stubFetch({ fail: () => true })
    await expect(loadYouClaims()).rejects.toBeDefined()
  })
})
