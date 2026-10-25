import { Link, Outlet, Route, Routes, useLocation, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import docsBundle from '../../generated/docs.bundle.json'
import { DocsHrefContext, DocsSourceActionsContext } from '../docs/docsLinks'
import { useReadingContext } from '../docs/readingContext'
import type { DocsBundle, SourceRef } from '../docs/types'
import { ArchitectureView } from '../docs/views/ArchitectureView'
import { DecisionsView } from '../docs/views/DecisionsView'
import { DevelopmentView } from '../docs/views/DevelopmentView'
import { HandbookView } from '../docs/views/HandbookView'
import { LearningView } from '../docs/views/LearningView'
import { OverviewView } from '../docs/views/OverviewView'
import { PackagesView } from '../docs/views/PackagesView'
import { SpecView } from '../docs/views/SpecView'
import { StateView } from '../docs/views/StateView'
import { docsLocation, docsRoute, v4DocsHref } from './devDocsPaths'
import { RoadmapMapView } from './RoadmapMapView'
import { SourceActions } from './SourceActions'
import './devDocsLocales'
import '../docs/docs.css'
import '../docs/reading.css'
import './dev-docs.css'

const bundle = docsBundle as DocsBundle
const sourceActions = (source: SourceRef) => <SourceActions source={source} />

/** The file each view reads, for its page-level "open in editor". */
const PAGE_SOURCE: Record<string, string> = {
  '': 'docs/handbook/index.yaml',
  architecture: 'docs/source/SPEC.yaml',
  spec: 'docs/source/SPEC.yaml',
  decisions: 'docs/source/DECISIONS.json',
  state: 'docs/source/CURRENT_STATE.json',
  development: 'docs/source/LOG.jsonl',
  learning: 'docs/source/LOG.jsonl',
  packages: 'ui/package.json',
  roadmap: 'docs/source/ROADMAP.yaml',
}

/**
 * DEV-DOCS-PORTAL-001: the nine docs views inside the V4 shell, read-only.
 * Mounted only from a dev build (`import.meta.env.DEV`) and never in the sandbox.
 * The views are the old /docs ones, unchanged; their links are mapped to
 * /next?view=docs&doc=… and their routes match a virtual /next/docs/… location.
 */
export function DevDocsView() {
  const location = useLocation()
  const [params] = useSearchParams()
  const virtual = { ...docsLocation(params.get('doc'), location.hash), state: location.state, key: location.key }
  return (
    <DocsHrefContext.Provider value={v4DocsHref}>
      <DocsSourceActionsContext.Provider value={sourceActions}>
      <Routes location={virtual}>
        <Route path="docs" element={<DevDocsLayout />}>
          <Route index element={<OverviewView />} />
          <Route path="handbook" element={<HandbookView />} />
          <Route path="handbook/:pageId" element={<HandbookView />} />
          <Route path="architecture" element={<ArchitectureView />} />
          <Route path="spec" element={<SpecView />} />
          <Route path="development" element={<DevelopmentView />} />
          <Route path="learning" element={<LearningView />} />
          <Route path="decisions" element={<DecisionsView />} />
          <Route path="state" element={<StateView />} />
          <Route path="packages" element={<PackagesView />} />
          <Route path="roadmap" element={<RoadmapMapView />} />
        </Route>
      </Routes>
      </DocsSourceActionsContext.Provider>
    </DocsHrefContext.Provider>
  )
}

const VIEWS = ['architecture', 'spec', 'decisions', 'state', 'development', 'learning', 'packages'] as const
// The docs home's architecture entry is the roadmap map; the SPEC graph and the LOG view keep their own rows.
const VIEW_LABEL: Partial<Record<(typeof VIEWS)[number], string>> = { architecture: 'devDocs:specGraph', development: 'docs:reading.views.development' }

function DevDocsLayout() {
  const { t } = useTranslation('docs')
  const { t: td } = useTranslation('devDocs')
  const location = useLocation()
  useReadingContext()
  const route = docsRoute(location.pathname)
  const pageId = route === 'handbook' ? location.pathname.split('/')[4] || bundle.handbook?.landing : undefined
  const system = new URLSearchParams(location.search).get('view') === 'system'
  const page = pageId ? bundle.handbook?.pages[pageId] : undefined
  const sourcePath = route === 'handbook' ? page?.source_path : system ? 'docs/source/CURRENT_STATE.json' : PAGE_SOURCE[route]
  const item = (to: string, label: string, on: boolean) => (
    <Link key={to} to={v4DocsHref(to)} aria-current={on ? 'page' : undefined} className={on ? 'is-active' : ''}>{label}</Link>
  )
  return (
    <div className="sn-docs">
      <nav className="sn-docs__toc" aria-label={td('toc')}>
        <p className="sn-docs__tag">{td('devOnly')}</p>
        {item('/docs', td('home'), route === '' && !system)}
        {item('/docs/roadmap', t('nav.architecture'), route === 'roadmap')}
        <h2>{td('handbook')}</h2>
        {bundle.handbook?.sections.map((section) => (
          <section key={section.id}>
            <h3 lang="zh-TW">{section.title}</h3>
            {section.pages.map((p) => item(`/docs/handbook/${p.id}`, p.title, pageId === p.id))}
          </section>
        ))}
        <h2>{td('reference')}</h2>
        {VIEWS.map((v) => item(`/docs/${v}`, t(VIEW_LABEL[v] ?? `nav.${v}`), route === v))}
        {item('/docs?view=system', t('reading.fullOverview'), route === '' && system)}
      </nav>
      <main className="sn-docs__main docs-shell docs-reading" data-sai-scroll tabIndex={-1}>
        {sourcePath && <div className="sn-docs__page"><code>{sourcePath}</code><SourceActions source={{ source_path: sourcePath, line: 1 }} /></div>}
        <Outlet context={bundle} />
        <footer className="docs-reading__footer"><span>{t('reading.snapshot', { version: bundle.spec.system.version, date: bundle.state.last_updated })}</span></footer>
      </main>
    </div>
  )
}
