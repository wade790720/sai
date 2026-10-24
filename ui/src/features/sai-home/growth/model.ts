import type { TFunction } from 'i18next'
import type { AdjustmentProposal, GrowthOutcome, MemoryItem } from '../../../lib/runtimeApi'

/**
 * Outcomes as they stand now, newest first. Changing a review's learned
 * sentence appends a new REFLECTION outcome for the same review (daily.py
 * save_review), so only the newest one per review is current.
 */
export function currentOutcomes(outcomes: GrowthOutcome[]): { runs: GrowthOutcome[]; reflections: GrowthOutcome[] } {
  const sorted = [...outcomes].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const seen = new Set<string>()
  const reflections = sorted.filter((o) => {
    if (o.origin !== 'DAILY_REVIEW') return false
    const key = o.review_id ?? o.id
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return { runs: sorted.filter((o) => o.origin !== 'DAILY_REVIEW'), reflections }
}

/** An outcome type or capability in the person's words; an unknown one stays as it is. */
export const outcomeWord = (t: TFunction, type: string | null | undefined) => (type ? t(`outcomeType.${type}`, { defaultValue: type }) : '')
// Run summaries say GENERAL; the review path says daily_review.
const capabilityWord = (t: TFunction, cap: string | null | undefined) => t(`capability.${(cap || 'general').toLowerCase()}`, { defaultValue: cap || '' })

/**
 * A12: a memory record's title and content, said from its structured data
 * (saiGrowth `memText.*`). A record made before that data existed has no
 * `metadata.kind`: its stored English text is shown as it is.
 */
export function memoryText(m: MemoryItem, t: TFunction): { title: string; content: string } {
  const md = m.metadata
  const raw = { title: m.title, content: m.content }
  if (md?.kind === 'pattern') {
    const count = md.case_count ?? m.evidence_count
    return {
      title: t('memText.patternTitle', { count, outcome: outcomeWord(t, md.outcome_type), capability: capabilityWord(t, md.capability) }),
      content: [t('memText.patternBody', { count }), md.feedback ? t('memText.patternFeedback', { feedback: md.feedback }) : ''].filter(Boolean).join(' '),
    }
  }
  if (md?.kind === 'run_case') {
    return {
      title: t('memText.runTitle', { outcome: outcomeWord(t, md.outcome_type), capability: capabilityWord(t, md.capability) }),
      content: [t('memText.runOutcome', { outcome: outcomeWord(t, md.outcome_type) }), md.feedback ? t('memText.runFeedback', { feedback: md.feedback }) : ''].filter(Boolean).join(' '),
    }
  }
  if (md?.kind === 'review_case') {
    const parts = [
      md.learned ? t('memText.learned', { text: md.learned }) : '',
      md.blocked ? t('memText.blocked', { text: md.blocked }) : '',
      md.done?.length ? t('memText.done', { text: md.done.join(t('memText.listSep')) }) : '',
    ].filter(Boolean)
    return { title: m.title, content: parts.length ? parts.join(' ') : m.content }
  }
  return raw
}

const REVIEW_CLASSES = ['REPEATED_FAILURE', 'ROUTING_ISSUE', 'CONTEXT_ISSUE', 'WORKFLOW_PATTERN']

/**
 * PROPOSAL-ZH-TW-001: a proposal's sentences, said from its structured data
 * (saiGrowth `propText.*`). A proposal made before that data existed, or of an
 * unknown review class, keeps its stored English text.
 */
export function proposalText(p: AdjustmentProposal, t: TFunction): { observation: string; change: string; risk: string } {
  const md = p.metadata
  if (!md?.review_class || !REVIEW_CLASSES.includes(md.review_class)) return { observation: p.observation, change: p.proposed_change, risk: p.risk }
  const vars = {
    count: md.outcome_count ?? 0,
    outcome: outcomeWord(t, md.outcome_type),
    capability: capabilityWord(t, md.capability),
    failed: md.failed_provider ?? '',
    target: md.suggested_target || t('propText.fallbackTarget'),
  }
  const at = `propText.${md.review_class}`
  return { observation: t(`${at}.observation`, vars), change: t(`${at}.change`, vars), risk: t(`${at}.risk`, vars) }
}
