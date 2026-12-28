import { beforeAll, expect, it } from 'vitest'
import i18n from '../i18n'
import { engineName, providerName, whereTo } from './engineName'

beforeAll(async () => { await i18n.changeLanguage('zh-TW') })

it('names the subscription and hides its placeholder model', () => {
  expect(engineName('codex_subscription', 'codex-default')).toBe('ChatGPT 訂閱')
  expect(engineName('codex_subscription', 'gpt-5.5', false, ' / ')).toBe('ChatGPT 訂閱 / gpt-5.5')
})

it('names a custom local engine by the model the person set, and 本機模型 when none is set', () => {
  expect(providerName('local_openai_compatible', 'Local model', 'qwen2.5:7b', true)).toBe('qwen2.5:7b（本機）')
  expect(engineName('local_openai_compatible', 'qwen2.5:7b', true)).toBe('qwen2.5:7b（本機）')
  expect(providerName('local_openai_compatible', 'Local model', '', true)).toBe('本機模型')
  expect(engineName('local_openai_compatible', '', true)).toBe('本機模型')
})

it('does not call a custom service 本機 when its host is another computer or not known', () => {
  for (const local of [false, undefined, null]) {
    expect(engineName('local_openai_compatible', 'qwen2.5:7b', local)).toBe('qwen2.5:7b')
    expect(engineName('local_openai_compatible', '', local)).toBe('自訂的模型服務')
    expect(whereTo(local)).toBe('要送出這台電腦')
  }
  expect(whereTo(true)).toBe('要交給本機的模型')
})

it('keeps a provider with no label and an empty route readable', () => {
  expect(engineName('anthropic', 'claude-x')).toBe('Claude · claude-x')
  expect(engineName('someday', null)).toBe('someday')
  expect(engineName(null, null)).toBe('')
})

it('prefers the locale name over the runtime label, which it uses only for an unknown provider', () => {
  expect(providerName('kimi', 'Kimi K3')).toBe('Kimi')
  expect(providerName('codex_subscription', 'ChatGPT 訂閱（Codex）')).toBe('ChatGPT 訂閱')
  expect(providerName('someday', 'Someday AI')).toBe('Someday AI')
})
