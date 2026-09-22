import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import enCommon from '../locales/en/common.json'
import enKnowledge from '../locales/en/knowledge.json'
import enArchitecture from '../locales/en/architecture.json'
import enDocs from '../locales/en/docs.json'
import enEntities from '../locales/en/knowledgeEntities.json'
import enHome from '../locales/en/home.json'
import enBoard from '../locales/en/board.json'

import zhCommon from '../locales/zh-TW/common.json'
import zhKnowledge from '../locales/zh-TW/knowledge.json'
import zhArchitecture from '../locales/zh-TW/architecture.json'
import zhDocs from '../locales/zh-TW/docs.json'
import zhEntities from '../locales/zh-TW/knowledgeEntities.json'
import zhHome from '../locales/zh-TW/home.json'
import zhBoard from '../locales/zh-TW/board.json'

import {
  DEFAULT_LOCALE,
  SUPPORTED_LOCALES,
  detectInitialLocale,
  isSupportedLocale,
  persistLocale,
  readStoredLocale,
  type AppLocale,
} from './locales'

export const i18nNamespaces = [
  'common',
  'knowledge',
  'architecture',
  'docs',
  'knowledgeEntities',
  'home',
  'board',
] as const

const resources = {
  en: {
    common: enCommon,
    knowledge: enKnowledge,
    architecture: enArchitecture,
    docs: enDocs,
    knowledgeEntities: enEntities,
    home: enHome,
    board: enBoard,
  },
  'zh-TW': {
    common: zhCommon,
    knowledge: zhKnowledge,
    architecture: zhArchitecture,
    docs: zhDocs,
    knowledgeEntities: zhEntities,
    home: zhHome,
    board: zhBoard,
  },
}

const initial = detectInitialLocale(readStoredLocale())

void i18n.use(initReactI18next).init({
  resources,
  lng: initial,
  fallbackLng: 'en',
  defaultNS: 'common',
  ns: [...i18nNamespaces],
  interpolation: { escapeValue: false },
  returnNull: false,
  returnEmptyString: false,
  // Missing keys fall back to English then key; never crash.
  saveMissing: false,
  react: { useSuspense: false },
})

if (typeof document !== 'undefined') {
  document.documentElement.lang = initial
  i18n.on('languageChanged', (lng) => {
    document.documentElement.lang = lng
  })
}

export async function setAppLocale(locale: AppLocale): Promise<void> {
  persistLocale(locale)
  await i18n.changeLanguage(locale)
}

export { i18n }
export { DEFAULT_LOCALE, SUPPORTED_LOCALES, detectInitialLocale, isSupportedLocale, persistLocale, readStoredLocale }
export type { AppLocale } from './locales'
export default i18n
