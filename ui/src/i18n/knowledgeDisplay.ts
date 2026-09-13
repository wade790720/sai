import type { TFunction } from 'i18next'
import i18n from './index'

/**
 * Presentation-only Knowledge label overlay.
 * Resolution: localized display name by stable ID → else canonical name.
 * Never mutates KnowledgeBundle / YAML.
 */
export function displayKnowledgeName(
  id: string,
  canonicalName: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  if (!id) return canonicalName
  const localized = t(id, { ns: 'knowledgeEntities', defaultValue: '' })
  // Ignore metadata keys like "_comment"
  if (!localized || localized.startsWith('_') || localized === id) {
    return canonicalName || id
  }
  return localized
}

/** Domain display: overlay by domain id, else layout/canonical label. */
export function displayDomainName(
  domainId: string,
  canonicalLabel: string,
  t: TFunction = i18n.t.bind(i18n),
): string {
  return displayKnowledgeName(domainId, canonicalLabel, t)
}
