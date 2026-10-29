import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../lib/runtimeApi', () => ({
  runtimeSetDomainDisplayName: vi.fn(async (id: string, name: string | null) => ({ id, label: 'x', display_name: name })),
  runtimeSuggestDomainNames: vi.fn(),
  runtimeReflexSettings: vi.fn(),
  runtimeKnowledgeMerge: vi.fn(),
  runtimeReviseCandidate: vi.fn(),
}))

import { runtimeSetDomainDisplayName } from '../../../lib/runtimeApi'
import type { PersonalWorldGraph } from '../../../lib/runtimeApi'
import { saveDomainName } from './KnowledgeInspector'
import { buildKnowledgeIndex } from './model'

const domain = (id: string, label: string, display_name?: string | null) =>
  ({ id, label, display_name, lifecycle: 'CANDIDATE', observation_count: 1, explicit_user_named: false, formation_reason: '', origin_mix: {}, independence_groups: [] })
const names = (domains: ReturnType<typeof domain>[]) => {
  const ix = buildKnowledgeIndex({
    universe: null, highlights: [], unplacedLabel: 'Unplaced',
    graph: { domains, placements: [] } as unknown as Pick<PersonalWorldGraph, 'domains' | 'placements'>,
  })
  return domains.map((d) => ix.domain.get(d.id)!)
}

describe('Domain name rule (DOMAIN-REFLEX-001)', () => {
  it('shows display_name when set, and keeps the label as the original name', () => {
    const [d] = names([domain('dom_1', '定價', '價格怎麼訂')])
    expect(d.label).toBe('價格怎麼訂')
    expect(d.formal).toBe('定價')
  })

  it('shows the label when display_name is missing, empty or the same', () => {
    const shown = names([domain('a', '定價'), domain('b', '行銷', null), domain('c', '品牌', '  '), domain('d', '設計', '設計')])
    expect(shown.map((d) => d.label)).toEqual(['定價', '行銷', '品牌', '設計'])
    expect(shown.map((d) => d.formal)).toEqual([undefined, undefined, undefined, undefined])
  })
})

describe('confirm or rename a plain name', () => {
  beforeEach(() => vi.mocked(runtimeSetDomainDisplayName).mockClear())

  it('saves a picked suggestion as display_name', async () => {
    await saveDomainName('dom_1', '生活開銷')
    expect(runtimeSetDomainDisplayName).toHaveBeenCalledWith('dom_1', '生活開銷')
  })

  it('saves a hand-typed name trimmed', async () => {
    await saveDomainName('dom_1', '  我的價格  ')
    expect(runtimeSetDomainDisplayName).toHaveBeenCalledWith('dom_1', '我的價格')
  })

  it('sends nothing for an empty name or one over 40 characters', async () => {
    await expect(saveDomainName('dom_1', '   ')).rejects.toThrow()
    await expect(saveDomainName('dom_1', '名'.repeat(41))).rejects.toThrow()
    await saveDomainName('dom_1', '名'.repeat(40))
    expect(runtimeSetDomainDisplayName).toHaveBeenCalledTimes(1)
  })
})
