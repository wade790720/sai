import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import { SceneExplorer } from './features/scene-map/SceneExplorer'
import { KnowledgeUniverseApp } from './features/knowledge-universe/KnowledgeUniverseApp'
import { DocsShell } from './features/docs/DocsShell'
import { OverviewView } from './features/docs/views/OverviewView'
import { ArchitectureView } from './features/docs/views/ArchitectureView'
import { SpecView } from './features/docs/views/SpecView'
import { DevelopmentView } from './features/docs/views/DevelopmentView'
import { LearningView } from './features/docs/views/LearningView'
import { DecisionsView } from './features/docs/views/DecisionsView'
import { StateView } from './features/docs/views/StateView'
import { PackagesView } from './features/docs/views/PackagesView'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<AppShell />} />
        <Route path="/map/*" element={<SceneExplorer />} />
        <Route path="/knowledge" element={<KnowledgeUniverseApp />} />
        <Route path="/docs" element={<DocsShell />}>
          <Route index element={<OverviewView />} />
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
    </BrowserRouter>
  )
}
