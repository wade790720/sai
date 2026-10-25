import { Suspense, lazy } from 'react'
import { useTranslation } from 'react-i18next'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { SearchShortcut } from './features/search/SearchShortcut'

const SaiHome = lazy(() =>
  import('./features/home/SaiHome').then((m) => ({ default: m.SaiHome })),
)
// V4 production home (plan decision D): served at /next until the Owner accepts it, then at /.
const SaiHomeNext = lazy(() =>
  import('./features/sai-home/SaiHomeNext').then((m) => ({ default: m.SaiHomeNext })),
)
const CoreStatesPreview = lazy(() =>
  import('./features/home/CoreStatesPreview').then((m) => ({ default: m.CoreStatesPreview })),
)
const AppShell = lazy(() =>
  import('./components/AppShell').then((m) => ({ default: m.AppShell })),
)
const SceneExplorer = lazy(() =>
  import('./features/scene-map/SceneExplorer').then((m) => ({ default: m.SceneExplorer })),
)
const KnowledgeUniverseApp = lazy(() =>
  import('./features/knowledge-universe/KnowledgeUniverseApp').then((m) => ({
    default: m.KnowledgeUniverseApp,
  })),
)
const DocsShell = lazy(() =>
  import('./features/docs/DocsShell').then((m) => ({ default: m.DocsShell })),
)
const ProviderKeysPage = lazy(() =>
  import('./features/settings/ProviderKeysPage').then((m) => ({
    default: m.ProviderKeysPage,
  })),
)
const OverviewView = lazy(() =>
  import('./features/docs/views/OverviewView').then((m) => ({ default: m.OverviewView })),
)
const ArchitectureView = lazy(() =>
  import('./features/docs/views/ArchitectureView').then((m) => ({ default: m.ArchitectureView })),
)
const SpecView = lazy(() =>
  import('./features/docs/views/SpecView').then((m) => ({ default: m.SpecView })),
)
const DevelopmentView = lazy(() =>
  import('./features/docs/views/DevelopmentView').then((m) => ({ default: m.DevelopmentView })),
)
const LearningView = lazy(() =>
  import('./features/docs/views/LearningView').then((m) => ({ default: m.LearningView })),
)
const DecisionsView = lazy(() =>
  import('./features/docs/views/DecisionsView').then((m) => ({ default: m.DecisionsView })),
)
const StateView = lazy(() =>
  import('./features/docs/views/StateView').then((m) => ({ default: m.StateView })),
)
const PackagesView = lazy(() =>
  import('./features/docs/views/PackagesView').then((m) => ({ default: m.PackagesView })),
)
const HandbookView = lazy(() =>
  import('./features/docs/views/HandbookView').then((m) => ({ default: m.HandbookView })),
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

export default function App() {
  return (
    <BrowserRouter>
      <SearchShortcut />
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/" element={<SaiHome />} />
          {/* The trailing * lets the dev docs portal match its own routes inside /next (DEV-DOCS-PORTAL-001). */}
          <Route path="/next/*" element={<SaiHomeNext />} />
          <Route path="/core-states" element={<CoreStatesPreview />} />
          <Route path="/shell" element={<AppShell />} />
          <Route path="/settings" element={<ProviderKeysPage />} />
          <Route path="/map/*" element={<SceneExplorer />} />
          <Route path="/knowledge" element={<KnowledgeUniverseApp />} />
          <Route path="/docs" element={<DocsShell />}>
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
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
