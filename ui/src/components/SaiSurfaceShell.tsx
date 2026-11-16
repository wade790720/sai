import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { BookOpen, Database, Home, Settings } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '../i18n/LanguageSwitcher'
import { DEV_MODE } from '../lib/devMode'
import '../design/tokens.css'
import './surface-shell.css'

/** Existing Home grammar, shared by Docs and Settings presentation. */
export function SaiSurfaceShell({ active, children }: { active: 'docs' | 'settings'; children: ReactNode }) {
  const { t } = useTranslation(['home', 'common'])
  const links = [{ to: '/', name: 'home', Icon: Home }, { to: '/knowledge', name: 'knowledge', Icon: Database }, { to: '/docs', name: 'docs', Icon: BookOpen }, { to: '/settings', name: 'settings', Icon: Settings }]
    .filter((l) => l.name !== 'docs' || DEV_MODE) // the /docs portal is dev-only (DEV-DOCS-PORTAL-001)
  return <div className="sai-home sai-product-surface" data-testid={`${active}-surface`}>
    <a className="sai-product-surface__skip" href="#sai-product-surface-content">{t('common:app.skipMain')}</a>
    <nav className="sai-home__rail" aria-label={t('common:nav.main')}>
      {links.map(({ to, name, Icon }) => <Link key={to} to={to} className={`sai-home__rail-btn${name === active ? ' is-active' : ''}`} aria-current={name === active ? 'page' : undefined}><Icon size={18} aria-hidden /><span className="sai-home__rail-label">{t(`home:nav.${name}`)}</span></Link>)}
    </nav>
    <div className="sai-home__body">
      <header className="sai-home__topbar"><Link to="/" className="sai-home__brand">Sai</Link><div className="sai-home__topbar-right"><LanguageSwitcher className="sai-home__language" /></div></header>
      <div className="sai-product-surface__scroll" data-sai-scroll>{children}</div>
    </div>
  </div>
}
