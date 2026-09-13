import { Link, NavLink, Outlet } from 'react-router-dom'
import docsBundle from '../../generated/docs.bundle.json'
import type { DocsBundle } from './types'

const NAV = [
  ['', 'Overview'],
  ['architecture', 'Architecture'],
  ['spec', 'Specification'],
  ['development', 'Development'],
  ['learning', 'Learning'],
  ['decisions', 'Decisions'],
  ['state', 'Current State'],
  ['packages', 'Packages'],
] as const

export function DocsShell() {
  const bundle = docsBundle as DocsBundle

  return (
    <div className="docs-shell">
      <header className="docs-shell__header">
        <div>
          <Link to="/" className="docs-shell__back">
            ← Live shell
          </Link>{' '}
          <Link to="/map" className="docs-shell__back">
            Semantic Zoom →
          </Link>
          <h1>Sai Knowledge</h1>
          <p>Living Documentation · structured source + visual portal</p>
        </div>
        <div className="docs-shell__meta">
          <span>v{bundle.spec.system.version}</span>
          <span>{bundle.state.phase}</span>
          <span className="docs-chip">IMPLEMENTATION STATE</span>
        </div>
      </header>

      <nav className="docs-shell__nav">
        {NAV.map(([path, label]) => (
          <NavLink
            key={path}
            to={path ? `/docs/${path}` : '/docs'}
            end={!path}
            className={({ isActive }) => (isActive ? 'is-active' : '')}
          >
            {label}
          </NavLink>
        ))}
      </nav>

      <main className="docs-shell__main">
        <Outlet context={bundle} />
      </main>
    </div>
  )
}
