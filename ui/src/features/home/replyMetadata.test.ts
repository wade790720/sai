import { describe, expect, it } from 'vitest'
import { replyMetadata } from './useConversation'

describe('replyMetadata (TRIGGERED-DISCOVERY-001)', () => {
  it('keeps the discovery hints of a just-answered reply', () => {
    const hint = { source_id: 'src_1', title: '行銷筆記', domain: '行銷' }
    expect(replyMetadata({ discovery: [hint] }).discovery).toEqual([hint])
  })

  it('keeps a lexical fallback the person can act on, and drops a hybrid turn', () => {
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'quota_exhausted' } }).retrieval)
      .toEqual({ mode: 'lexical', reason: 'quota_exhausted' })
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'provider_resting', cause: 'timeout' } }).retrieval)
      .toEqual({ mode: 'lexical', reason: 'timeout' })
    expect(replyMetadata({ retrieval: { mode: 'hybrid', pool: 3 } }).retrieval).toBeUndefined()
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'explicit_selection' } }).retrieval).toBeUndefined()
  })

  it('gives an empty list when the reply has no hints', () => {
    expect(replyMetadata({}).discovery).toEqual([])
    expect(replyMetadata(undefined).discovery).toEqual([])
    expect(replyMetadata({ discovery: 'x' }).discovery).toEqual([])
  })
})
