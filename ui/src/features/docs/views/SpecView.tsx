import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'

export function SpecView() {
  const bundle = useOutletContext<DocsBundle>()
  const [selected, setSelected] = useState(bundle.spec.principles[0]?.id ?? '')
  const principle = bundle.spec.principles.find((p) => p.id === selected)
  const [showSource, setShowSource] = useState(false)

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h2>Specification</h2>
        <button type="button" className="docs-ghost" onClick={() => setShowSource((s) => !s)}>
          {showSource ? 'Hide source' : 'View source'}
        </button>
      </div>
      {showSource ? (
        <pre className="docs-source">{JSON.stringify(bundle.spec, null, 2)}</pre>
      ) : (
        <div className="docs-grid-2">
          <ul className="docs-list">
            {bundle.spec.principles.map((p) => (
              <li key={p.id}>
                <button type="button" className={selected === p.id ? 'is-active' : ''} onClick={() => setSelected(p.id)}>
                  ✓ {p.title}
                </button>
              </li>
            ))}
          </ul>
          <aside className="docs-panel">
            {principle && (
              <>
                <h3>{principle.title}</h3>
                <StatusBadge status={principle.status} />
                <p>{principle.summary}</p>
              </>
            )}
            <h4 className="docs-mt">Core modules</h4>
            <div className="docs-chips">
              {bundle.spec.core_modules.map((m) => (
                <span key={m.id}>{m.title}</span>
              ))}
            </div>
            <h4 className="docs-mt">Permissions</h4>
            <ul className="docs-kv">
              {Object.entries(bundle.spec.permissions || {}).map(([k, v]) => (
                <li key={k}>
                  <span>{k}</span>
                  <em>{v}</em>
                </li>
              ))}
            </ul>
          </aside>
        </div>
      )}
    </div>
  )
}
