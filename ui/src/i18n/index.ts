import i18n, { type BackendModule, type ResourceKey } from 'i18next'
import { initReactI18next } from 'react-i18next'

import zhCommon from '../locales/zh-TW/common.json'
import zhHome from '../locales/zh-TW/home.json'
import zhBoard from '../locales/zh-TW/board.json'
import zhSaiShell from '../locales/zh-TW/saiShell.json'
import zhSaiChat from '../locales/zh-TW/saiChat.json'
import zhSaiSetup from '../locales/zh-TW/saiSetup.json'
import zhSaiHighlight from '../locales/zh-TW/saiHighlight.json'
import zhSaiKnowledge from '../locales/zh-TW/saiKnowledge.json'
import zhSaiSelf from '../locales/zh-TW/saiSelf.json'
import zhSaiWorkspace from '../locales/zh-TW/saiWorkspace.json'

import {
  DEFAULT_LOCALE,
  SUPPORTED_LOCALES,
  detectInitialLocale,
  isSupportedLocale,
  persistLocale,
  readStoredLocale,
  type AppLocale,
} from './locales'

/** The namespaces every screen may use. The dev docs add theirs (devDocs, docs) when they load. */
export const i18nNamespaces = [
  'common',
  'home',
  'board',
  'saiShell',
  'saiChat',
  'saiSetup',
  'saiHighlight',
  'saiKnowledge',
  'saiSelf',
  'saiWorkspace',
] as const

/** zh-TW, the default, ships in the main chunk; English comes in as its own chunks the first time it is needed. */
const bundled = {
  'zh-TW': {
    common: zhCommon,
    home: zhHome,
    board: zhBoard,
    saiShell: zhSaiShell,
    saiChat: zhSaiChat,
    saiSetup: zhSaiSetup,
    saiHighlight: zhSaiHighlight,
    saiKnowledge: zhSaiKnowledge,
    saiSelf: zhSaiSelf,
    saiWorkspace: zhSaiWorkspace,
  },
}

// The dev docs import docs.json themselves.
const english = import.meta.glob<{ default: ResourceKey }>(['../locales/en/*.json', '!../locales/en/docs.json'])

/**
 * Loads English on demand: as the start language or on a switch.
 * i18next waits for it before it reports the new language, so a switch never shows keys.
 */
const lazyEnglish: BackendModule = {
  type: 'backend',
  init: () => undefined,
  read(lng, ns, done) {
    const load = english[`../locales/${lng}/${ns}.json`]
    if (!load) return done(new Error(`no ${lng}/${ns}.json to load`), false)
    load().then((m) => done(null, m.default), (err: Error) => done(err, false))
  },
}

const initial = detectInitialLocale(readStoredLocale())

const loaded = i18n.use(lazyEnglish).use(initReactI18next).init({
  resources: bundled,
  partialBundledLanguages: true,
  lng: initial,
  // zh-TW is bundled and has every key en has (tests/ui/test_ui_i18n.py checks), so a zh-TW start never fetches English.
  fallbackLng: 'zh-TW',
  load: 'currentOnly',
  defaultNS: 'common',
  ns: [...i18nNamespaces],
  interpolation: { escapeValue: false },
  returnNull: false,
  returnEmptyString: false,
  saveMissing: false,
  react: { useSuspense: false },
})

if (typeof document !== 'undefined') {
  document.documentElement.lang = initial
  i18n.on('languageChanged', (lng) => {
    document.documentElement.lang = lng
  })
}

/** Resolves when the start language's strings are in. Only an English start waits for a chunk. */
export const i18nReady: Promise<unknown> = initial in bundled ? Promise.resolve() : loaded

export async function setAppLocale(locale: AppLocale): Promise<void> {
  persistLocale(locale)
  await i18n.changeLanguage(locale)
}

export { i18n }
export { DEFAULT_LOCALE, SUPPORTED_LOCALES, detectInitialLocale, isSupportedLocale, persistLocale, readStoredLocale }
export type { AppLocale } from './locales'
export default i18n
