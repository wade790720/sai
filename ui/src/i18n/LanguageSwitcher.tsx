import { useTranslation } from 'react-i18next'
import { Button } from '../components/Button'
import { setAppLocale } from './index'
import { SUPPORTED_LOCALES, type AppLocale } from './locales'
import './LanguageSwitcher.css'

const CHOICES: { locale: AppLocale; label: string }[] = [
  { locale: 'zh-TW', label: 'app.langZh' },
  { locale: 'en', label: 'app.langEn' },
]

/** `shared` draws the two choices with the shared Button (the chosen one is pressed); without it, the look from before the shared controls. */
export function LanguageSwitcher({ className = '', shared = false }: { className?: string; shared?: boolean }) {
  const { i18n, t } = useTranslation('common')
  const current = (SUPPORTED_LOCALES.includes(i18n.language as AppLocale)
    ? i18n.language
    : i18n.language?.startsWith('zh')
      ? 'zh-TW'
      : 'en') as AppLocale

  return (
    <div
      className={`${shared ? 'sai-lang-shared' : 'sai-lang'} ${className}`.trim()}
      role="group"
      aria-label={t('app.language')}
    >
      {CHOICES.map(({ locale, label }) => shared ? (
        <Button key={locale} variant="text" aria-pressed={current === locale} onClick={() => void setAppLocale(locale)}>{t(label)}</Button>
      ) : (
        <button
          key={locale}
          type="button"
          className={current === locale ? 'is-active' : ''}
          aria-pressed={current === locale}
          onClick={() => void setAppLocale(locale)}
        >
          {t(label)}
        </button>
      ))}
    </div>
  )
}
