import { Suspense, lazy } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { SearchShortcut } from './features/search/SearchShortcut'
import { DEV_MODE } from './lib/devMode'
import { ComponentShowcase } from './components/showcase/entry'

const SaiWorkspace = lazy(() => import('./features/v84/SaiWorkspace').then((m) => ({ default: m.SaiWorkspace })))
// DEV-DOCS-PORTAL-001: a static condition, so a production build drops the portal and its chunk.
const StandaloneDevDocs = DEV_MODE
  ? lazy(() => import('./features/dev-docs/StandaloneDevDocs').then((m) => ({ default: m.StandaloneDevDocs })))
  : null

/** Views the workspace opens itself; any other ?view= is an old link. */
const WORKSPACE_VIEWS = ['settings', 'knowledge']
/** Parameters of screens that no longer exist; a link that carries one lands on a clean /. */
const GONE_PARAMS = ['legacy', 'video', 'skill', 'grow']

function DevDocs() {
  const navigate = useNavigate()
  return StandaloneDevDocs && <StandaloneDevDocs onMode={(next) => { if (next !== 'docs') navigate('/') }} />
}

function HomeEntry() {
  const { pathname, search } = useLocation()
  if (!['/', '/today', '/chats', '/map'].includes(pathname)) return <Navigate to="/" replace />
  const params = new URLSearchParams(search)
  const view = params.get('view')
  if (StandaloneDevDocs && view === 'docs') return <DevDocs />
  if (ComponentShowcase && view === 'components') return <ComponentShowcase />
  if (GONE_PARAMS.some((p) => params.has(p)) || (view !== null && !WORKSPACE_VIEWS.includes(view))) return <Navigate to="/" replace />
  return <SaiWorkspace />
}

function RouteFallback() {
  const { t } = useTranslation('common')
  return (
    <div
      style={{
        padding: 24,
        color: '#c5d0d4',
        background: '#020404',
        minHeight: '100vh',
        fontFamily: 'system-ui, sans-serif',
      }}
    >
      {t('app.loading')}
    </div>
  )
}

/** /next and /next/* land on / and keep the query and hash. */
function LegacyNextRedirect() {
  const { search, hash } = useLocation()
  return <Navigate to={{ pathname: '/', search, hash }} replace />
}

export default function App() {
  return (
    <BrowserRouter>
      <SearchShortcut />
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/next" element={<LegacyNextRedirect />} />
          <Route path="/next/*" element={<LegacyNextRedirect />} />
          <Route path="*" element={<HomeEntry />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
