/**
 * @vitest-environment happy-dom
 *
 * ClaimStore write helpers must notify the star map. The map listens for sai:claims
 * and refetches library claims only.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CLAIMS_CHANGED_EVENT, runtimeEssence, runtimeResearchClaimPropose } from './runtimeApi'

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

describe('ClaimStore write notifications', () => {
  it('emits sai:claims after essence and research propose writes', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/v1/essence')) {
        return json({
          ok: true,
          summary: '',
          claims: [],
          evidence: [],
          source_ids: [],
        })
      }
      if (url.includes('/v1/research/') && url.includes('/propose')) {
        return json({ ok: true, candidate: { id: 'cand_1' }, existing: false })
      }
      return json({ ok: false })
    }))

    const seen: string[] = []
    const onClaims = () => { seen.push('claims') }
    window.addEventListener(CLAIMS_CHANGED_EVENT, onClaims)
    try {
      await runtimeEssence({ region_id: 'dom_price' })
      await runtimeResearchClaimPropose('run_1', 0)
      expect(seen).toEqual(['claims', 'claims'])
    } finally {
      window.removeEventListener(CLAIMS_CHANGED_EVENT, onClaims)
    }
  })
})
