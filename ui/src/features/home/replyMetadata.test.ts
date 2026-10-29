import { describe, expect, it } from 'vitest'
import { replyMetadata } from './useConversation'

describe('replyMetadata (TRIGGERED-DISCOVERY-001)', () => {
  it('keeps the discovery hints of a just-answered reply', () => {
    const hint = { source_id: 'src_1', title: '行銷筆記', domain: '行銷' }
    expect(replyMetadata({ discovery: [hint] }).discovery).toEqual([hint])
  })

  it('gives an empty list when the reply has no hints', () => {
    expect(replyMetadata({}).discovery).toEqual([])
    expect(replyMetadata(undefined).discovery).toEqual([])
    expect(replyMetadata({ discovery: 'x' }).discovery).toEqual([])
  })
})
