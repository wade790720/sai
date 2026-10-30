import { Suspense, lazy } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { SearchShortcut } from './features/search/SearchShortcut'

const SaiHomeNext = lazy(() =>
  import('./features/sai-home/SaiHomeNext').then((m) => ({ default: m.SaiHomeNext })),
)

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
          <Route path="/" element={<SaiHomeNext />} />
          <Route path="/next" element={<LegacyNextRedirect />} />
          <Route path="/next/*" element={<LegacyNextRedirect />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
