import { Link, NavLink, Outlet } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import docsBundle from '../../generated/docs.bundle.json'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import type { DocsBundle } from './types'

export function DocsShell() {
  const { t } = useTranslation(['docs', 'common'])
  const bundle = docsBundle as DocsBundle
  // CURRENT_STATE.phase is a long narrative paragraph that grows every ticket;
  // the header only has room for its opening label. Full text stays on hover
  // and on the 目前狀態 page.
  const phaseLabel = bundle.state.phase.split('. ').slice(0, 2).join('. ')

  const NAV = [
    ['', t('nav.overview')],
    ['handbook', t('nav.handbook')],
    ['architecture', t('nav.architecture')],
    ['spec', t('nav.spec')],
    ['development', t('nav.development')],
    ['learning', t('nav.learning')],
    ['decisions', t('nav.decisions')],
    ['state', t('nav.state')],
    ['packages', t('nav.packages')],
  ] as const

  return (
    <div className="docs-shell">
      <header className="docs-shell__header">
        <div className="docs-shell__title">
          <Link to="/" className="docs-shell__back">
            ← {t('common:nav.liveShell')}
          </Link>{' '}
          <Link to="/map" className="docs-shell__back">
            {t('semanticZoom')}
          </Link>
          <h1>{t('title')}</h1>
          <p>{t('subtitle')}</p>
        </div>
        <div className="docs-shell__meta">
          <LanguageSwitcher />
          <span>v{bundle.spec.system.version}</span>
          <span className="docs-shell__phase" title={bundle.state.phase}>
            {phaseLabel}
          </span>
          <span className="docs-chip">{t('implementationState')}</span>
        </div>
      </header>

      <nav className="docs-shell__nav">
        {NAV.map(([path, label]) => (
          <NavLink
            key={path}
            to={path ? `/docs/${path}` : '/docs'}
            end={!path}
            className={({ isActive }) => (isActive ? 'is-active' : '')}
          >
            {label}
          </NavLink>
        ))}
      </nav>

      <main className="docs-shell__main">
        <Outlet context={bundle} />
      </main>
    </div>
  )
}
