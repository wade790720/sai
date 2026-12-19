import { describe, expect, it } from 'vitest'
import { takeSseBlocks, turnEventFromBlock } from './chat'

describe('turn event frames', () => {
  it('reads a stage, a chunk, the answer and the end, and ignores a ping', () => {
    const ping = turnEventFromBlock(': ping')
    expect(ping).toBeNull()
    expect(turnEventFromBlock('event: stage\ndata: {"stage":"retrieving"}')).toEqual({ kind: 'stage', stage: 'retrieving' })
    expect(turnEventFromBlock('event: stage\ndata: {"stage":"preparing","cite_ids":["S1","S2"]}')).toEqual({
      kind: 'stage',
      stage: 'preparing',
      cite_ids: ['S1', 'S2'],
    })
    expect(turnEventFromBlock('event: chunk\ndata: {"text":"甲"}')).toEqual({ kind: 'chunk', text: '甲' })
    const answer = turnEventFromBlock('event: answer\ndata: {"ok":true,"response":{"text":"甲"}}')
    expect(answer?.kind).toBe('answer')
    expect(turnEventFromBlock('event: end\ndata: {}')).toEqual({ kind: 'end' })
    expect(turnEventFromBlock('event: error\ndata: {"ok":false,"error":"thread_not_found"}')).toMatchObject({
      kind: 'error',
      body: { error: 'thread_not_found' },
    })
  })

  it('keeps a frame that arrives in two reads', () => {
    const first = takeSseBlocks('', 'event: chunk\ndata: {"text":"甲"}')
    expect(first.blocks).toEqual([])
    const second = takeSseBlocks(first.rest, '\n\nevent: end\ndata: {}\n\n')
    expect(second.blocks).toHaveLength(2)
    expect(turnEventFromBlock(second.blocks[0])).toEqual({ kind: 'chunk', text: '甲' })
    expect(turnEventFromBlock(second.blocks[1])).toEqual({ kind: 'end' })
  })
})
