import { describe, expect, it } from 'vitest'
import type { ConversationMessage } from '../../../lib/runtimeApi'
import { matchServerIds } from './messageIds'

describe('matchServerIds', () => {
  const m = (id: string, role: string, content: string, run_id?: string): ConversationMessage =>
    ({ id, role, content, run_id, thread_id: 't', workspace_id: 'w', created_at: '' })
  it('maps the fresh turn from the newest message back', () => {
    const local = [m('msg_1', 'USER', 'hi'), m('msg_2', 'ASSISTANT', 'hello', 'r1'), m('pending-9', 'USER', 'next '), m('assistant-r2', 'ASSISTANT', 'reply', 'r2')]
    const server = [m('msg_2', 'ASSISTANT', 'hello', 'r1'), m('msg_3', 'USER', 'next'), m('msg_4', 'ASSISTANT', 'reply', 'r2')]
    expect(matchServerIds(local, server)).toEqual({ 'pending-9': 'msg_3', 'assistant-r2': 'msg_4' })
  })
  it('stops at the first mismatch instead of guessing', () => {
    const local = [m('pending-1', 'USER', 'a'), m('assistant-r9', 'ASSISTANT', 'x', 'r9')]
    const server = [m('msg_1', 'USER', 'a'), m('msg_2', 'ASSISTANT', 'x', 'other')]
    expect(matchServerIds(local, server)).toEqual({})
  })
})
