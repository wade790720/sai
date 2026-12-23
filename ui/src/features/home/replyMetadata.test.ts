import { describe, expect, it } from 'vitest'
import { replyMetadata } from './useConversation'

describe('replyMetadata', () => {
  it('keeps a lexical fallback the person can act on, and drops a hybrid turn', () => {
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'quota_exhausted' } }).retrieval)
      .toEqual({ mode: 'lexical', reason: 'quota_exhausted' })
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'provider_resting', cause: 'timeout' } }).retrieval)
      .toEqual({ mode: 'lexical', reason: 'timeout' })
    expect(replyMetadata({ retrieval: { mode: 'hybrid', pool: 3 } }).retrieval).toBeUndefined()
    expect(replyMetadata({ retrieval: { mode: 'lexical', reason: 'explicit_selection' } }).retrieval).toBeUndefined()
  })
})
