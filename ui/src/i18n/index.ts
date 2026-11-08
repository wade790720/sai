import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import enCommon from '../locales/en/common.json'
import enKnowledge from '../locales/en/knowledge.json'
import enArchitecture from '../locales/en/architecture.json'
import enDocs from '../locales/en/docs.json'
import enEntities from '../locales/en/knowledgeEntities.json'
import enHome from '../locales/en/home.json'
import enBoard from '../locales/en/board.json'
import enSaiShell from '../locales/en/saiShell.json'
import enSaiChat from '../locales/en/saiChat.json'
import enSaiSetup from '../locales/en/saiSetup.json'
import enSaiHighlight from '../locales/en/saiHighlight.json'
import enSaiKnowledge from '../locales/en/saiKnowledge.json'
import enSaiDaily from '../locales/en/saiDaily.json'
import enSaiGrowth from '../locales/en/saiGrowth.json'
import enSaiVideo from '../locales/en/saiVideo.json'
import enSaiSkills from '../locales/en/saiSkills.json'
import enSaiSandbox from '../locales/en/saiSandbox.json'
import enSaiSelf from '../locales/en/saiSelf.json'
import enSaiWorkspace from '../locales/en/saiWorkspace.json'

import zhCommon from '../locales/zh-TW/common.json'
import zhKnowledge from '../locales/zh-TW/knowledge.json'
import zhArchitecture from '../locales/zh-TW/architecture.json'
import zhDocs from '../locales/zh-TW/docs.json'
import zhEntities from '../locales/zh-TW/knowledgeEntities.json'
import zhHome from '../locales/zh-TW/home.json'
import zhBoard from '../locales/zh-TW/board.json'
import zhSaiShell from '../locales/zh-TW/saiShell.json'
import zhSaiChat from '../locales/zh-TW/saiChat.json'
import zhSaiSetup from '../locales/zh-TW/saiSetup.json'
import zhSaiHighlight from '../locales/zh-TW/saiHighlight.json'
import zhSaiKnowledge from '../locales/zh-TW/saiKnowledge.json'
import zhSaiDaily from '../locales/zh-TW/saiDaily.json'
import zhSaiGrowth from '../locales/zh-TW/saiGrowth.json'
import zhSaiVideo from '../locales/zh-TW/saiVideo.json'
import zhSaiSkills from '../locales/zh-TW/saiSkills.json'
import zhSaiSandbox from '../locales/zh-TW/saiSandbox.json'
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

export const i18nNamespaces = [
  'common',
  'knowledge',
  'architecture',
  'docs',
  'knowledgeEntities',
  'home',
  'board',
  'saiShell',
  'saiChat',
  'saiSetup',
  'saiHighlight',
  'saiKnowledge',
  'saiDaily',
  'saiGrowth',
  'saiVideo',
  'saiSkills',
  'saiSandbox',
  'saiSelf',
  'saiWorkspace',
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
    saiShell: enSaiShell,
    saiChat: enSaiChat,
    saiSetup: enSaiSetup,
    saiHighlight: enSaiHighlight,
    saiKnowledge: enSaiKnowledge,
    saiDaily: enSaiDaily,
    saiGrowth: enSaiGrowth,
    saiVideo: enSaiVideo,
    saiSkills: enSaiSkills,
    saiSandbox: enSaiSandbox,
    saiSelf: enSaiSelf,
    saiWorkspace: enSaiWorkspace,
  },
  'zh-TW': {
    common: zhCommon,
    knowledge: zhKnowledge,
    architecture: zhArchitecture,
    docs: zhDocs,
    knowledgeEntities: zhEntities,
    home: zhHome,
    board: zhBoard,
    saiShell: zhSaiShell,
    saiChat: zhSaiChat,
    saiSetup: zhSaiSetup,
    saiHighlight: zhSaiHighlight,
    saiKnowledge: zhSaiKnowledge,
    saiDaily: zhSaiDaily,
    saiGrowth: zhSaiGrowth,
    saiVideo: zhSaiVideo,
    saiSkills: zhSaiSkills,
    saiSandbox: zhSaiSandbox,
    saiSelf: zhSaiSelf,
    saiWorkspace: zhSaiWorkspace,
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
