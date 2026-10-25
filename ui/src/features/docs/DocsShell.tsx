import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ArrowUpRight, MoreHorizontal } from 'lucide-react'
import { SaiSurfaceShell } from '../../components/SaiSurfaceShell'
import docsBundle from '../../generated/docs.bundle.json'
import type { DocsBundle } from './types'
import { useReadingContext } from './readingContext'
import './docs.css' // not global any more: the portal is dev-only (DEV-DOCS-PORTAL-001)
import './reading.css'

export function DocsShell() {
  const { t } = useTranslation('docs')
  const location = useLocation()
  const bundle = docsBundle as DocsBundle
  useReadingContext()
  const route = location.pathname.split('/')[2] || ''
  const sourceMode = new URLSearchParams(location.search).get('source') === '1'
  const sources: Record<string, { file: string; value: unknown }> = { spec: { file: 'SPEC.yaml', value: bundle.spec }, state: { file: 'CURRENT_STATE.json', value: bundle.state }, decisions: { file: 'DECISIONS.json', value: bundle.decisions }, development: { file: 'LOG.jsonl', value: bundle.log } }
  const source = sourceMode ? sources[route] : undefined
  const sourceLinks = [['spec?source=1', 'SPEC.yaml', 'spec'], ['decisions?source=1', 'DECISIONS.json', 'decisions'], ['development?source=1', 'LOG.jsonl', 'development'], ['state?source=1', 'CURRENT_STATE.json', 'state']] as const
  const extras = [['handbook', 'handbook'], ['architecture', 'architecture'], ['learning', 'learning'], ['packages', 'packages']] as const
  return <SaiSurfaceShell active="docs">
    <main className="docs-shell docs-reading sai-surface-layout" id="sai-product-surface-content" tabIndex={-1}>
      <nav className="docs-reading__areas" aria-label={t('reading.areas')}>
        <NavLink to="/docs" end className={({ isActive }) => isActive || route === 'handbook' ? 'is-active' : ''}>{t('reading.know')}</NavLink>
        <NavLink to="/docs/architecture" className={({ isActive }) => isActive ? 'is-active' : ''}>{t('reading.work')}</NavLink>
        <NavLink to="/docs/state" className={({ isActive }) => isActive ? 'is-active' : ''}>{t('reading.progress')}</NavLink>
        <details className="docs-reading__sources" onKeyDown={e => { if (e.key === 'Escape') { e.currentTarget.open = false; e.currentTarget.querySelector('summary')?.focus(); e.stopPropagation() } }}>
          <summary aria-label={t('reading.sources')}><span className="docs-reading__sources-label">{t('reading.sources')}</span><MoreHorizontal className="docs-reading__sources-icon" size={18} aria-hidden /></summary>
          <div className="docs-reading__source-menu"><p>{t('reading.sourceIntro')}</p>
            {sourceLinks.map(([path, file, label]) => <Link key={path} to={`/docs/${path}`} state={{ docsFocus: true }} onClick={e => { e.currentTarget.closest('details')!.open = false }}><span>{t(`nav.${label}`)}</span><code>{file}</code></Link>)}
            <div className="docs-reading__extra-links">{extras.map(([path, label]) => <Link key={path} to={`/docs/${path}`} state={{ docsFocus: true }} onClick={e => { e.currentTarget.closest('details')!.open = false }}>{t(`nav.${label}`)}</Link>)}<Link to="/docs?view=system">{t('reading.fullOverview')}</Link><Link to="/map">{t('semanticZoom')}</Link></div>
          </div>
        </details>
      </nav>
      {source ? <section className="docs-reading__raw"><h1 tabIndex={-1} data-reading-heading>{source.file}</h1><p>{t('reading.snapshot', { version: bundle.spec.system.version, date: bundle.state.last_updated })}</p><p>{t('reading.parsedSource')}</p><Link className="docs-reading__plain-link" to={`/docs/${route}`} state={{ docsFocus: true }}>{t('reading.readView')}</Link><pre tabIndex={0} aria-label={source.file}>{JSON.stringify(source.value, null, 2)}</pre><a href={`https://github.com/wade790720/sai/blob/codex/sai-core-contextual-hud/docs/source/${source.file}`} target="_blank" rel="noreferrer">{t('reading.publishedSource')}<ArrowUpRight size={14} aria-hidden /></a></section> : <Outlet context={bundle} />}
      <footer className="docs-reading__footer"><span>{t('reading.snapshot', { version: bundle.spec.system.version, date: bundle.state.last_updated })}</span><Link to="/docs/spec?source=1">{t('reading.sourceOfTruth')}</Link></footer>
    </main>
  </SaiSurfaceShell>
}
