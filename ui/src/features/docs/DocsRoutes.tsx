import { Route, Routes } from 'react-router-dom'
import { DocsShell } from './DocsShell'
import { ArchitectureView } from './views/ArchitectureView'
import { DecisionsView } from './views/DecisionsView'
import { DevelopmentView } from './views/DevelopmentView'
import { HandbookView } from './views/HandbookView'
import { LearningView } from './views/LearningView'
import { OverviewView } from './views/OverviewView'
import { PackagesView } from './views/PackagesView'
import { SpecView } from './views/SpecView'
import { StateView } from './views/StateView'

/** The old /docs portal. App mounts it in a dev build only (DEV-DOCS-PORTAL-001, architect O1). */
export function DocsRoutes() {
  return (
    <Routes>
      <Route element={<DocsShell />}>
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
    </Routes>
  )
}
