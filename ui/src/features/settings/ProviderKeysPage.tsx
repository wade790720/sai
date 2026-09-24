import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, ArrowLeft, Cpu, Globe2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { ProviderControl } from './ProviderControl'
import { RuntimeControl } from './RuntimeControl'
import './settings.css'

type SettingsSection = 'general' | 'engines' | 'runtime'

const sections = [
  { id: 'general', label: 'settings.general', icon: Globe2, group: 'personal' },
  { id: 'engines', label: 'settings.engines', icon: Cpu, group: 'system' },
  { id: 'runtime', label: 'settings.runtime', icon: Activity, group: 'system' },
] as const

function selectedSection(value: string | null): SettingsSection {
  return sections.find((section) => section.id === value)?.id ?? 'general'
}

/** Local settings navigation; provider keys remain inside their engine drawer. */
export function ProviderKeysPage() {
  const { t } = useTranslation('common')
  const [params] = useSearchParams()
  const [epoch, setEpoch] = useState(0)
  const active = selectedSection(params.get('section'))
  const activeSection = sections.find((section) => section.id === active) ?? sections[0]

  return (
    <div className="sai-settings">
      <aside className="sai-settings__sidebar" aria-label={t('settings.title')}>
        <Link to="/" className="sai-settings__back">
          <ArrowLeft size={16} aria-hidden="true" />
          {t('settings.back')}
        </Link>
        <div className="sai-settings__brand">
          <span className="sai-settings__brand-mark" aria-hidden="true">S</span>
          <span>{t('settings.title')}</span>
        </div>
        <nav className="sai-settings__nav" aria-label={t('settings.categories')}>
          {(['personal', 'system'] as const).map((group) => (
            <div className="sai-settings__nav-group" key={group}>
              <p className="sai-settings__nav-heading">{t(`settings.${group}`)}</p>
              {sections.filter((section) => section.group === group).map((section) => {
                const Icon = section.icon
                return (
                  <Link
                    key={section.id}
                    to={`/settings?section=${section.id}`}
                    className={`sai-settings__nav-link${active === section.id ? ' is-active' : ''}`}
                    aria-current={active === section.id ? 'page' : undefined}
                  >
                    <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                    <span>{t(section.label)}</span>
                  </Link>
                )
              })}
            </div>
          ))}
        </nav>
      </aside>

      <main className="sai-settings__main" id="settings-content">
        <div className="sai-settings__content">
          <header className="sai-settings__header">
            <p className="sai-settings__eyebrow">{t('settings.title')}</p>
            <h1>{t(activeSection.label)}</h1>
            <p className="sai-settings__lead">{t(`settings.${active}Lead`)}</p>
          </header>

          {active === 'general' && (
            <section className="sai-settings__language" aria-labelledby="sai-settings-language-title">
              <div>
                <h2 id="sai-settings-language-title">{t('app.language')}</h2>
                <p>{t('settings.languageHint')}</p>
              </div>
              <LanguageSwitcher />
            </section>
          )}

          {active === 'engines' && <ProviderControl refreshToken={epoch} />}
          {active === 'runtime' && (
            <RuntimeControl onUp={() => setEpoch((value) => value + 1)} />
          )}
        </div>
      </main>
    </div>
  )
}
