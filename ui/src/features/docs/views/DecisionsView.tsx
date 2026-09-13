import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'

type Decision = {
  id: string
  title: string
  status: string
  date?: string
  spec_version?: string
  context?: string
  decision: string
  reason?: string
  consequences?: string[] | string
  area?: string
}

function listDecisions(bundle: DocsBundle): Decision[] {
  const raw = bundle.decisions
  if (Array.isArray(raw)) return raw
  return raw?.decisions || []
}

export function DecisionsView() {
  const bundle = useOutletContext<DocsBundle>()
  const list = listDecisions(bundle)
  const [selected, setSelected] = useState(list[0]?.id ?? '')

  const decision = list.find((d) => d.id === selected)

  return (
    <div className="docs-view">
      <h2>Decisions</h2>
      {list.length === 0 ? (
        <p className="docs-empty">No decisions recorded.</p>
      ) : (
        <div className="docs-grid-2">
          <ul className="docs-list">
            {list.map((d) => (
              <li key={d.id}>
                <button type="button" className={selected === d.id ? 'is-active' : ''} onClick={() => setSelected(d.id)}>
                  <strong>{d.id}</strong> {d.title}
                  <StatusBadge status={d.status} />
                </button>
              </li>
            ))}
          </ul>
          <aside className="docs-panel">
            {decision && (
              <>
                <h3>
                  {decision.id} · {decision.title}
                </h3>
                <StatusBadge status={decision.status} />
                {decision.context && (
                  <>
                    <h4>Context</h4>
                    <p>{decision.context}</p>
                  </>
                )}
                {decision.decision && (
                  <>
                    <h4>Decision</h4>
                    <p>{decision.decision}</p>
                  </>
                )}
                {decision.reason && (
                  <>
                    <h4>Reason</h4>
                    <p>{decision.reason}</p>
                  </>
                )}
                {decision.consequences && (
                  <>
                    <h4>Consequences</h4>
                    <p>
                      {Array.isArray(decision.consequences)
                        ? decision.consequences.join(' ')
                        : decision.consequences}
                    </p>
                  </>
                )}
                <p className="docs-muted">
                  {decision.date} · spec {decision.spec_version}
                </p>
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  )
}
