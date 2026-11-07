import { describe, expect, it } from 'vitest'
import { PHASES, phaseIndexFor, stateForEvents } from './phases'

const ev = (event_type: string, sequence: number) => ({ event_type, sequence })

describe('chat phases', () => {
  it('shows the Librarian after the answer, not 思考中', () => {
    const events = [ev('model.request.started', 1), ev('model.request.completed', 2), ev('librarian.started', 3)]
    const state = stateForEvents(events)
    expect(state).toBe('RELATING')
    expect(PHASES[phaseIndexFor(state)].key).toBe('relating')
  })

  it('moves on to the reply once the response starts', () => {
    const events = [ev('librarian.started', 3), ev('librarian.completed', 4), ev('core.response.started', 5)]
    expect(PHASES[phaseIndexFor(stateForEvents(events))].key).toBe('responding')
  })
})
