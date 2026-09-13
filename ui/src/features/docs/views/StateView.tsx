import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'

const FILTERS = ['ALL', 'verified', 'partial', 'mock', 'broken', 'planned', 'not-implemented'] as const

export function StateView() {
  const bundle = useOutletContext<DocsBundle>()
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>('ALL')

  const systems = useMemo(() => {
    const entries = Object.entries(bundle.state.systems)
    if (filter === 'ALL') return entries
    return entries.filter(([, m]) => m.status === filter)
  }, [bundle.state.systems, filter])

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h2>Current State</h2>
        <div className="docs-toggle docs-toggle--wrap">
          {FILTERS.map((f) => (
            <button key={f} type="button" className={filter === f ? 'is-active' : ''} onClick={() => setFilter(f)}>
              {f}
            </button>
          ))}
        </div>
      </div>
      <p className="docs-muted">
        Snapshot · last updated {bundle.state.last_updated} · IMPLEMENTATION STATE (not live telemetry)
      </p>
      <ul className="docs-kv docs-kv--tall">
        {systems.map(([id, meta]) => (
          <li key={id}>
            <div>
              <strong>{id}</strong>
              {meta.note && <span className="docs-muted"> — {meta.note}</span>}
            </div>
            <StatusBadge status={meta.status} />
          </li>
        ))}
      </ul>
      {bundle.state.next_priorities?.length ? (
        <>
          <h3 className="docs-mt">Next priorities</h3>
          <ul>
            {bundle.state.next_priorities.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </>
      ) : null}
    </div>
  )
}
