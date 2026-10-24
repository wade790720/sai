import { expect, it } from 'vitest'
import { answerShown, canContinue, lastTurn, recentMessages } from './answerTurn'

const m = (id: string, role: string) => ({ id, role })

it('shows the last question and only a reply that came after it', () => {
  expect(lastTurn([])).toEqual({ question: null, answer: null })
  expect(lastTurn([m('q1', 'USER')])).toEqual({ question: m('q1', 'USER'), answer: null })
  expect(lastTurn([m('q1', 'USER'), m('a1', 'ASSISTANT'), m('q2', 'USER')])).toEqual({ question: m('q2', 'USER'), answer: null })
  expect(lastTurn([m('q1', 'USER'), m('a1', 'ASSISTANT'), m('q2', 'USER'), m('a2', 'ASSISTANT')])).toEqual({ question: m('q2', 'USER'), answer: m('a2', 'ASSISTANT') })
})

it('shows the whole thread in the card, newest last, at most 12 messages', () => {
  const thread = Array.from({ length: 15 }, (_, i) => m(`m${i}`, i % 2 ? 'ASSISTANT' : 'USER'))
  expect(recentMessages(thread).map((x) => x.id)).toEqual(thread.slice(3).map((x) => x.id))
  expect(recentMessages(thread.slice(0, 3))).toEqual(thread.slice(0, 3))
})

it('shows the card, and hides the center composer, only once its thread has a turn', () => {
  expect(answerShown(false, [m('q1', 'USER')], false)).toBe(false)
  expect(answerShown(true, [], false)).toBe(false) // the first question has not been sent yet
  expect(answerShown(true, [], true)).toBe(true)
  expect(answerShown(true, [m('q1', 'USER')], false)).toBe(true)
})

it('continues only the card thread, with text, while no reply is in progress', () => {
  expect(canContinue({ threadId: 't1', reasoning: false, input: 'and then?' })).toBe(true)
  expect(canContinue({ threadId: null, reasoning: false, input: 'and then?' })).toBe(false) // would open a new thread
  expect(canContinue({ threadId: 't1', reasoning: true, input: 'and then?' })).toBe(false)
  expect(canContinue({ threadId: 't1', reasoning: false, input: '  ' })).toBe(false)
})
