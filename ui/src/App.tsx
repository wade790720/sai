import { Suspense, lazy } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { SearchShortcut } from './features/search/SearchShortcut'
import { inSandbox } from './features/sai-home/sandbox/mode'

const SaiHomeNext = lazy(() =>
  import('./features/sai-home/SaiHomeNext').then((m) => ({ default: m.SaiHomeNext })),
)
const SaiWorkspace = lazy(() => import('./features/v84/SaiWorkspace').then((m) => ({ default: m.SaiWorkspace })))

function HomeEntry() {
  const { pathname, search, hash } = useLocation()
  if (!['/', '/today', '/chats', '/map', '/legacy'].includes(pathname)) return <Navigate to="/" replace />
  const params = new URLSearchParams(search)
  const legacy = inSandbox() || params.has('legacy') || params.has('video') || params.has('thread') || params.has('highlight') || params.has('skill') || params.has('grow') || (params.has('view') && params.get('view') !== 'settings')
  if (legacy && pathname !== '/legacy') return <Navigate to={{ pathname: '/legacy', search, hash }} replace />
  return pathname === '/legacy' ? <><a style={{ position: 'fixed', right: 20, bottom: 12, zIndex: 100 }} href="/today">v8.4</a><SaiHomeNext /></> : <SaiWorkspace />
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
