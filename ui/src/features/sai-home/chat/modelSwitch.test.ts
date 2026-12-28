import { expect, it } from 'vitest'
import en from '../../../locales/en/saiChat.json'
import zh from '../../../locales/zh-TW/saiChat.json'
import { SWITCH_REASONS, switchReasonKey, switchesOf } from './modelSwitch'

it('reads the switches on a message and drops malformed rows', () => {
  const raw = [
    { provider: 'qwen', from: 'a', to: 'b', reason: 'QUOTA_EXHAUSTED' },
    { provider: 'codex_subscription', from: 'gpt', to: 'llama', reason: 'PROVIDER_ERROR', to_local: true, fewer_sources: true },
    { from: 1 }, null, 'x',
  ]
  expect(switchesOf(raw)).toEqual([
    { provider: 'qwen', from: 'a', to: 'b', toProvider: '', reason: 'QUOTA_EXHAUSTED', local: false, toLocal: false, fewerSources: false },
    { provider: 'codex_subscription', from: 'gpt', to: 'llama', toProvider: '', reason: 'PROVIDER_ERROR', local: false, toLocal: true, fewerSources: true },
  ])
  expect(switchesOf(undefined)).toEqual([])
})

it('has words for every reason in both languages', () => {
  for (const key of [...SWITCH_REASONS, 'other', 'line', 'fewerSources', 'subscription']) {
    expect((zh.switch as Record<string, string>)[key]).toBeTruthy()
    expect((en.switch as Record<string, string>)[key]).toBeTruthy()
  }
  expect(switchReasonKey('ANSWERED_LAST')).toBe('ANSWERED_LAST')
  expect(switchReasonKey('TIMEOUT')).toBe('other')
  expect(switchReasonKey('QUOTA_EXHAUSTED')).toBe('QUOTA_EXHAUSTED')
  expect(switchReasonKey('EMPTY_ANSWER')).toBe('EMPTY_ANSWER')
})
