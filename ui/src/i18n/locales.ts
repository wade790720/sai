/** Supported human UI locales. Extend here — do not invent empty locale files. */
export const SUPPORTED_LOCALES = ['zh-TW', 'en'] as const

export type AppLocale = (typeof SUPPORTED_LOCALES)[number]

export const DEFAULT_LOCALE: AppLocale = 'zh-TW'

export const LOCALE_STORAGE_KEY = 'sai.ui.locale'

export function isSupportedLocale(value: string | null | undefined): value is AppLocale {
  return Boolean(value && (SUPPORTED_LOCALES as readonly string[]).includes(value))
}

/** Resolve locale: saved → browser → zh-TW prototype default. */
export function detectInitialLocale(
  stored: string | null | undefined,
  browserLangs: readonly string[] = typeof navigator !== 'undefined' ? navigator.languages || [navigator.language] : [],
): AppLocale {
  if (isSupportedLocale(stored)) return stored

  for (const raw of browserLangs) {
    const lang = (raw || '').trim()
    if (!lang) continue
    if (isSupportedLocale(lang)) return lang
    const lower = lang.toLowerCase()
    if (lower.startsWith('zh')) {
      // Treat any Chinese browser preference as zh-TW for this prototype.
      return 'zh-TW'
    }
    if (lower.startsWith('en') && isSupportedLocale('en')) return 'en'
  }

  return DEFAULT_LOCALE
}

export function readStoredLocale(): string | null {
  try {
    return localStorage.getItem(LOCALE_STORAGE_KEY)
  } catch {
    return null
  }
}

export function persistLocale(locale: AppLocale): void {
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, locale)
  } catch {
    /* ignore quota / private mode */
  }
}
