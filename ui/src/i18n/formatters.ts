import type { TFunction } from 'i18next'
import i18n from './index'

/**
 * Presentation helpers — never mutate machine enums.
 * Prefer translation keys over duplicated switch statements.
 */

export function formatStatus(status: string, t: TFunction = i18n.t.bind(i18n)): string {
  const key = `status.${status}`
  const translated = t(key, { ns: 'common', defaultValue: '' })
  return translated || status
}

export function formatRelationType(
  relationType: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  const key = `relationTypes.${relationType}`
  const translated = t(key, { ns: 'knowledge', defaultValue: '' })
  if (translated) return translated
  return relationType.replaceAll('_', ' ')
}

export function formatKnowledgeType(
  type: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  const key = `types.${type}`
  const translated = t(key, { ns: 'knowledge', defaultValue: '' })
  return translated || type
}

export function formatScopeKind(
  kind: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  const key = `scope.${kind}`
  const translated = t(key, { ns: 'common', defaultValue: '' })
  return translated || kind
}

export function formatStance(
  stance: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  const key = `stance.${stance}`
  const translated = t(key, { ns: 'knowledge', defaultValue: '' })
  return translated || stance
}

/** Localized edge label; keeps relationType enum untouched on the edge model. */
export function formatEdgeLabel(
  edge: { aggregated?: boolean; memberCount?: number; relationType: string },
  t: TFunction = i18n.t.bind(i18n),
): string {
  if (edge.aggregated) {
    return t('relationTypes.relationshipsCount', {
      ns: 'knowledge',
      count: edge.memberCount || 1,
    })
  }
  return formatRelationType(edge.relationType, t)
}
