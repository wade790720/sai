import { expect, it } from 'vitest'
import { lastTurn } from './answerTurn'

const m = (id: string, role: string) => ({ id, role })

it('shows the last question and only a reply that came after it', () => {
  expect(lastTurn([])).toEqual({ question: null, answer: null })
  expect(lastTurn([m('q1', 'USER')])).toEqual({ question: m('q1', 'USER'), answer: null })
  expect(lastTurn([m('q1', 'USER'), m('a1', 'ASSISTANT'), m('q2', 'USER')])).toEqual({ question: m('q2', 'USER'), answer: null })
  expect(lastTurn([m('q1', 'USER'), m('a1', 'ASSISTANT'), m('q2', 'USER'), m('a2', 'ASSISTANT')])).toEqual({ question: m('q2', 'USER'), answer: m('a2', 'ASSISTANT') })
})
