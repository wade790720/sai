import { summaryTokens, type RuntimeTrace, type SummaryToken, type TraceStep } from './runtimeTrace'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** Human presentation of recorded facts only; no text from a turn or context item. */
export function summaryText(token: SummaryToken, t: Translate): string {
  switch (token.key) {
    case 'personal': case 'knowledge': case 'sources': case 'addedKnowledge': case 'read':
      return t(`circuit.sum.${token.key}`, { n: token.n })
    case 'model': return providerText(token.provider, t)
    case 'research': return t('circuit.sum.research', { stage: t(`circuit.researchStage.${token.stage}`, { defaultValue: token.stage }) })
    case 'searched': return t('circuit.sum.searched', { n: token.n, provider: providerText(token.provider, t) })
    case 'seconds': return t('circuit.seconds', { s: token.s })
    default: return t(`circuit.sum.${token.key}`)
  }
}

export function providerText(provider: string, t: Translate): string {
  return t(`board:chip.provider_${provider}`, { defaultValue: provider })
}

export function currentStep(trace: RuntimeTrace | null): TraceStep | undefined {
  return trace?.steps.findLast((step) => step.status === 'active')
}

export function answerSummary(trace: RuntimeTrace | null, t: Translate): string {
  if (!trace) return t('circuit.waiting')
  if (trace.answer === 'unknown') return t('circuit.answer.unknown')
  if (trace.answer === 'running' && trace.steps.length === 0) return t('circuit.waiting')
  const active = currentStep(trace)
  const latestAttempt = trace.attempts.findLast((attempt) => attempt.ok === null)
  const route = trace.final ?? (active?.module === 'model' ? latestAttempt : undefined)
  return [
    t(`circuit.answer.${trace.answer}`),
    route ? [providerText(route.provider, t), route.model].filter(Boolean).join(' · ') : null,
    trace.fellBack ? t('circuit.fellBack') : null,
  ].filter(Boolean).join(' · ')
}

/** Existing recorded identity without detailed steps is not an active wait. */
export function timelineEmptyMessage(trace: RuntimeTrace | null, t: Translate): string {
  return t(trace ? 'circuit.noDetailedRecords' : 'circuit.waiting')
}

export function contextSummary(trace: RuntimeTrace | null, t: Translate): string {
  if (!trace) return ''
  const keys = new Set(['personal', 'knowledge', 'sources', 'read', 'readTitleOnly', 'readFailed', 'research', 'searched'])
  const parts = summaryTokens(trace).filter((token) => keys.has(token.key)).map((token) => summaryText(token, t))
  const counts = trace.inputCounts
  if (counts?.personal === 0 && counts.knowledge === 0) parts.push(t('circuit.noPersonalKnowledge'))
  // This is the Knowledge source input, not a claim that no page was read.
  if (counts?.sources === 0 && counts.knowledge !== 0) parts.push(t('circuit.noKnowledgeSources'))
  if (counts?.conversation) parts.push(t('circuit.conversationCount', { n: counts.conversation }))
  if (counts?.memory) parts.push(t('circuit.memoryCount', { n: counts.memory }))
  return parts.join(' · ')
}

export function backgroundSummary(trace: RuntimeTrace | null, t: Translate): string {
  if (!trace || trace.background === 'none') return ''
  const known = summaryTokens(trace).filter((token) => ['addedKnowledge', 'worldUpdated', 'noWorldUpdate'].includes(token.key))
  return [t(`circuit.background.${trace.background}`), ...known.map((token) => summaryText(token, t))].join(' · ')
}

/** Individual known counts may be rendered even when their sibling is unknown. */
export function stepDetail(step: TraceStep, trace: RuntimeTrace, t: Translate): string {
  const amount = (key: string, count: number | undefined) => count === undefined ? null : t(`circuit.count.${key}`, { n: count })
  switch (step.module) {
    case 'growth': return step.status === 'succeeded' ? amount('knowledgeAdded', trace.changes.knowledge) ?? '' : ''
    case 'world': return step.status === 'succeeded' ? [amount('self', trace.changes.selfItems), amount('signals', trace.changes.signals)].filter(Boolean).join(' · ') : ''
    case 'domain': return step.status === 'succeeded' ? [amount('domains', trace.changes.domains), amount('placements', trace.changes.placements)].filter(Boolean).join(' · ') : ''
    case 'research': return [step.code ? t(`circuit.researchStage.${step.code}`, { defaultValue: step.code }) : null,
      amount('researchSources', step.count), step.detail !== undefined ? t('circuit.researchClaims', { n: Number(step.detail) }) : null].filter(Boolean).join(' · ')
    case 'search': return [step.detail ? providerText(step.detail, t) : null, amount('searches', step.count), step.code].filter(Boolean).join(' · ')
    case 'model': return trace.final ? [providerText(trace.final.provider, t), trace.final.model].filter(Boolean).join(' · ') : ''
    case 'response': return trace.answerMs === undefined ? '' : t('circuit.seconds', { s: (trace.answerMs / 1000).toFixed(1) })
    case 'read': return [step.detail, step.code, amount('read', step.count)].filter(Boolean).join(' · ')
    default: return [step.detail, step.count === undefined ? null : String(step.count)].filter((value) => value !== undefined && value !== null && value !== '').join(' · ')
  }
}

export function transitionAnnouncement(trace: RuntimeTrace | null, unavailable: boolean, t: Translate): string {
  if (unavailable) return t('circuit.unavailable')
  if (!trace || trace.answer === 'unknown' || trace.answer === 'running') return ''
  if (trace.answer === 'failed') return t('circuit.answer.failed')
  if (trace.background === 'failed') return t('circuit.background.failed')
  if (trace.background === 'queued' || trace.background === 'running') return t('circuit.srDigesting')
  if (trace.background === 'succeeded') return t('circuit.srDone')
  return t('circuit.srAnswered')
}
