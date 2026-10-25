import { expect, it } from 'vitest'
import en from '../../../locales/en/saiChat.json'
import zh from '../../../locales/zh-TW/saiChat.json'
import { SWITCH_REASONS, switchReasonKey, switchesOf } from './modelSwitch'

it('reads the switches on a message and drops malformed rows', () => {
  const raw = [{ provider: 'qwen', from: 'a', to: 'b', reason: 'QUOTA_EXHAUSTED' }, { from: 1 }, null, 'x']
  expect(switchesOf(raw)).toEqual([{ provider: 'qwen', from: 'a', to: 'b', reason: 'QUOTA_EXHAUSTED' }])
  expect(switchesOf(undefined)).toEqual([])
})

it('has words for every reason in both languages', () => {
  for (const key of [...SWITCH_REASONS, 'other', 'line']) {
    expect((zh.switch as Record<string, string>)[key]).toBeTruthy()
    expect((en.switch as Record<string, string>)[key]).toBeTruthy()
  }
  expect(switchReasonKey('TIMEOUT')).toBe('other')
  expect(switchReasonKey('QUOTA_EXHAUSTED')).toBe('QUOTA_EXHAUSTED')
})
