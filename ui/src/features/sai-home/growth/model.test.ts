import { expect, it } from 'vitest'
import i18next from 'i18next'
import type { AdjustmentProposal, GrowthOutcome, MemoryItem } from '../../../lib/runtimeApi'
import en from '../../../locales/en/saiGrowth.json'
import zh from '../../../locales/zh-TW/saiGrowth.json'
import { currentOutcomes, memoryText, proposalText } from './model'

const o = (id: string, at: string, origin: GrowthOutcome['origin'], review_id: string | null = null): GrowthOutcome =>
  ({ id, run_id: origin === 'RUN' ? `run_${id}` : '', created_at: at, outcome_type: origin === 'RUN' ? 'SUCCESS' : 'REFLECTION', result: id, feedback: '', user_confirmed: true, origin, review_id })

it('keeps only the newest reflection per review and splits run outcomes out', () => {
  const { runs, reflections } = currentOutcomes([
    o('old', '2026-10-20T10:00:00+00:00', 'DAILY_REVIEW', 'drv_a'),
    o('run1', '2026-10-21T10:00:00+00:00', 'RUN'),
    o('new', '2026-10-22T10:00:00+00:00', 'DAILY_REVIEW', 'drv_a'),
    o('other', '2026-10-19T10:00:00+00:00', 'DAILY_REVIEW', 'drv_b'),
  ])
  expect(reflections.map((r) => r.id)).toEqual(['new', 'other'])
  expect(runs.map((r) => r.id)).toEqual(['run1'])
})

it('treats a reflection without a review id as its own entry', () => {
  const { reflections } = currentOutcomes([o('a', '2026-10-20', 'DAILY_REVIEW'), o('b', '2026-10-21', 'DAILY_REVIEW')])
  expect(reflections.map((r) => r.id)).toEqual(['b', 'a'])
})

const mem = (kind: MemoryItem['kind'], title: string, content: string, metadata?: MemoryItem['metadata']): MemoryItem =>
  ({ id: 'm', kind, status: 'OBSERVED', title, content, source_run_ids: [], independence_keys: [], evidence_count: 2, created_at: '2026-10-24', metadata })

it('says a memory record in zh-TW from its structured data; an old record keeps its own text (A12)', async () => {
  const i18n = i18next.createInstance()
  await i18n.init({ lng: 'zh-TW', ns: ['saiGrowth'], defaultNS: 'saiGrowth', resources: { 'zh-TW': { saiGrowth: zh } } })
  const t = i18n.getFixedT('zh-TW', 'saiGrowth')
  expect(memoryText(mem('PATTERN', '2 similar REFLECTION cases — daily_review', 'x', { kind: 'pattern', outcome_type: 'REFLECTION', capability: 'daily_review', case_count: 2, feedback: '' }), t).title)
    .toBe('2 個相似的「覆盤心得」案例 · 每日覆盤')
  expect(memoryText(mem('CASE', 't', 'Outcome: PARTIAL. User feedback: half', { kind: 'run_case', outcome_type: 'PARTIAL', capability: 'general', feedback: 'half' }), t).content)
    .toBe('結果：部分有用。 你的回饋：half')
  expect(memoryText(mem('CASE', 'GENERAL run — PARTIAL', 'x', { kind: 'run_case', outcome_type: 'PARTIAL', capability: 'GENERAL' }), t).title)
    .toBe('一般回覆 · 部分有用')
  expect(memoryText(mem('CASE', 't', 'Learned: a Blocked: b Done: c; d', { kind: 'review_case', learned: 'a', blocked: '', done: ['c', 'd'] }), t).content)
    .toBe('學到：a 完成：c；d')
  // made before A12: no metadata, or metadata without a kind
  expect(memoryText(mem('CASE', 'general run — PARTIAL', 'Outcome: PARTIAL. User feedback: half'), t))
    .toEqual({ title: 'general run — PARTIAL', content: 'Outcome: PARTIAL. User feedback: half' })
  expect(memoryText(mem('CASE', 'old', 'Outcome: ACCEPTED.', { outcome_type: 'ACCEPTED', capability: 'chat' }), t).content).toBe('Outcome: ACCEPTED.')
})

const prop = (metadata?: AdjustmentProposal['metadata']): AdjustmentProposal =>
  ({ id: 'p', created_at: '2026-10-24', source_review_id: 'r', source_run_ids: [], observation: 'raw obs', proposed_change: 'raw change',
    target_scope: 'WORKFLOW', expected_benefit: '', risk: 'raw risk', confidence: 0.6, status: 'PROPOSED', metadata })

it('says a proposal in zh-TW from its structured data; an old proposal keeps its raw text (PROPOSAL-ZH-TW-001)', async () => {
  const i18n = i18next.createInstance()
  await i18n.init({ lng: 'zh-TW', ns: ['saiGrowth'], defaultNS: 'saiGrowth', resources: { 'zh-TW': { saiGrowth: zh } } })
  const t = i18n.getFixedT('zh-TW', 'saiGrowth')
  const failed = proposalText(prop({ review_class: 'REPEATED_FAILURE', outcome_count: 2, outcome_type: 'REJECTED', capability: 'GENERAL', direction: 'negative' }), t)
  expect(failed.observation).toBe('在這個工作區，一般任務有 2 次「沒用」的結果。')
  expect(failed.risk).toBe('可能讓探索變慢，或多一些流程。')
  const routing = proposalText(prop({ review_class: 'ROUTING_ISSUE', outcome_count: 3, capability: 'chat', failed_provider: 'kimi', suggested_target: 'anthropic' }), t)
  expect(routing.change).toBe('chat任務優先用 anthropic，不用 kimi。')
  expect(proposalText(prop({ review_class: 'ROUTING_ISSUE', outcome_count: 3, capability: 'chat', failed_provider: 'kimi', suggested_target: null }), t).observation)
    .toBe('kimi 在chat任務失敗了 3 次，改由 備用模型 完成。')
  // made before PROPOSAL-ZH-TW-001: no metadata, empty metadata, or an unknown class
  for (const old of [prop(), prop({}), prop({ review_class: 'SOMETHING_NEW' })]) {
    expect(proposalText(old, t)).toEqual({ observation: 'raw obs', change: 'raw change', risk: 'raw risk' })
  }
})

it('says a proposal in en with matching strings', async () => {
  const i18n = i18next.createInstance()
  await i18n.init({ lng: 'en', ns: ['saiGrowth'], defaultNS: 'saiGrowth', resources: { en: { saiGrowth: en } } })
  const t = i18n.getFixedT('en', 'saiGrowth')
  expect(proposalText(prop({ review_class: 'WORKFLOW_PATTERN', outcome_count: 2, outcome_type: 'ACCEPTED', capability: 'general', direction: 'positive' }), t).observation)
    .toBe('2 accepted or successful general outcomes share the same workflow shape.')
})
