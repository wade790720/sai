import { Suspense, lazy } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { SearchShortcut } from './features/search/SearchShortcut'

const SaiHome = lazy(() =>
  import('./features/home/SaiHome').then((m) => ({ default: m.SaiHome })),
)
// V4 production home (plan decision D): served at /next until the Owner accepts it, then at /.
const SaiHomeNext = lazy(() =>
  import('./features/sai-home/SaiHomeNext').then((m) => ({ default: m.SaiHomeNext })),
)
// DEV-DOCS-PORTAL-001 (architect O1): the old /docs portal is dev-only too. A static condition, so a
// production build has no docs chunk; there /docs falls through to the redirect home.
const DocsRoutes = import.meta.env.DEV
  ? lazy(() => import('./features/docs/DocsRoutes').then((m) => ({ default: m.DocsRoutes })))
  : null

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

/** /next/* lets the dev docs portal match its own routes inside /next; any real subpath goes back to /next. */
function NextRoute() {
  return useLocation().pathname === '/next' ? <SaiHomeNext /> : <Navigate to="/next" replace />
}

export default function App() {
  return (
    <BrowserRouter>
      <SearchShortcut />
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/" element={<SaiHome />} />
          <Route path="/next/*" element={<NextRoute />} />
          {DocsRoutes && <Route path="/docs/*" element={<DocsRoutes />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
