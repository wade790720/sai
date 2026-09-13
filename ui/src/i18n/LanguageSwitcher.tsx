import { useTranslation } from 'react-i18next'
import { setAppLocale } from './index'
import { SUPPORTED_LOCALES, type AppLocale } from './locales'
import './LanguageSwitcher.css'

export function LanguageSwitcher({ className = '' }: { className?: string }) {
  const { i18n, t } = useTranslation('common')
  const current = (SUPPORTED_LOCALES.includes(i18n.language as AppLocale)
    ? i18n.language
    : i18n.language?.startsWith('zh')
      ? 'zh-TW'
      : 'en') as AppLocale

  return (
    <div
      className={`sai-lang ${className}`.trim()}
      role="group"
      aria-label={t('app.language')}
    >
      <button
        type="button"
        className={current === 'zh-TW' ? 'is-active' : ''}
        aria-pressed={current === 'zh-TW'}
        onClick={() => void setAppLocale('zh-TW')}
      >
        {t('app.langZh')}
      </button>
      <button
        type="button"
        className={current === 'en' ? 'is-active' : ''}
        aria-pressed={current === 'en'}
        onClick={() => void setAppLocale('en')}
      >
        {t('app.langEn')}
      </button>
    </div>
  )
}
