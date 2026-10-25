import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { ArrowRight, ArrowUpRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { DocsBundle } from './types'
import { useDocsHref } from './docsLinks'

export function ReadingOverview() {
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const [params] = useSearchParams()
  const href = useDocsHref()
  const reference = params.get('layout') === 'reference'
  const paths = [{ path: '/docs/handbook/what-is-sai', title: 'know', hint: 'knowHint' }, { path: '/docs/handbook/overview', title: 'work', hint: 'workHint' }, { path: '/docs/state', title: 'progress', hint: 'progressHint' }]
  return <div className={`docs-reading__landing${reference ? ' is-reference' : ''}`} data-testid="docs-landing" data-layout={reference ? 'reference' : 'journey'}>
    <header className="docs-reading__welcome"><h1 tabIndex={-1} data-reading-heading>{t('reading.title')}</h1><p>{t('reading.intro')}</p><Link className="docs-reading__start" to={href('/docs/handbook/what-is-sai')} state={{ docsFocus: true }}>{t('reading.start')}<ArrowRight size={18} aria-hidden /></Link><p className="docs-reading__provenance">{t('reading.introSource')}</p></header>
    <section className="docs-reading__paths" aria-label={t('reading.paths')}>{paths.map(({ path, title, hint }) => <Link key={path} to={href(path)} state={{ docsFocus: true }}><div><h2>{t(`reading.${title}`)}</h2><p>{t(`reading.${hint}`)}</p></div><ArrowRight size={18} aria-hidden /></Link>)}</section>
    <details className="docs-reading__appendix" open={reference || undefined}><summary>{t('reading.technical')}</summary><p>{t('reading.narrativeVsSource')}</p><div className="docs-reading__appendix-links"><Link to={href('/docs/spec?source=1')} state={{ docsFocus: true }}>SPEC.yaml<ArrowUpRight size={15} aria-hidden /></Link><Link to={href('/docs/decisions?source=1')} state={{ docsFocus: true }}>DECISIONS.json<ArrowUpRight size={15} aria-hidden /></Link><Link to={href('/docs/development?source=1')} state={{ docsFocus: true }}>LOG.jsonl<ArrowUpRight size={15} aria-hidden /></Link><Link to={href('/docs/state?source=1')} state={{ docsFocus: true }}>CURRENT_STATE.json<ArrowUpRight size={15} aria-hidden /></Link></div><p>{t('reading.version', { version: bundle.spec.system.version })}</p></details>
  </div>
}
