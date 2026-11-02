import i18n from 'i18next'
import { DEFAULT_LOCALE } from './locales'

const collators = new Map<string, Intl.Collator>()

/**
 * Compare display labels in the UI language. A bare localeCompare uses the
 * machine's locale, so the same list sorted differently on a zh-TW and an
 * en-US computer (Han first vs Latin first).
 */
export function compareLabels(a: string, b: string): number {
  const lang = i18n.resolvedLanguage || i18n.language || DEFAULT_LOCALE
  let collator = collators.get(lang)
  if (!collator) {
    collator = new Intl.Collator(lang)
    collators.set(lang, collator)
  }
  return collator.compare(a, b)
}
