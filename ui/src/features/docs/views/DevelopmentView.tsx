import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { DocsBundle, LogEntry } from '../types'
import { StatusBadge } from '../components/StatusBadge'

type Filter = 'ALL' | 'SUCCESS' | 'PARTIAL' | 'FAILED' | 'ROLLED_BACK'

export function DevelopmentView() {
  const bundle = useOutletContext<DocsBundle>()
  const [filter, setFilter] = useState<Filter>('ALL')
  const [selected, setSelected] = useState<LogEntry | null>(null)

  const entries = useMemo(() => {
    const list = filter === 'ALL' ? bundle.log : bundle.log.filter((e) => e.result === filter)
    return list.slice(0, 40)
  }, [bundle.log, filter])

  const chartData = useMemo(() => {
    const counts = bundle.log_counts
    return Object.entries(counts).map(([name, value]) => ({ name, value }))
  }, [bundle.log_counts])

  const byArea = useMemo(() => {
    const map = new Map<string, number>()
    for (const e of bundle.log) {
      const area = (e.task_id || 'OTHER').split('-')[0] || 'OTHER'
      map.set(area, (map.get(area) || 0) + 1)
    }
    return [...map.entries()].map(([name, value]) => ({ name, value }))
  }, [bundle.log])

  const hasHistory = bundle.log.length > 0

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h2>Development</h2>
        <div className="docs-toggle">
          {(['ALL', 'SUCCESS', 'PARTIAL', 'FAILED'] as Filter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? 'is-active' : ''} onClick={() => setFilter(f)}>
              {f}
            </button>
          ))}
        </div>
      </div>

      {!hasHistory ? (
        <p className="docs-empty">Not enough history yet.</p>
      ) : (
        <>
          <section className="docs-grid-2">
            <div className="docs-chart">
              <h3>Results</h3>
              {chartData.length === 0 ? (
                <p className="docs-empty">Not enough history yet.</p>
              ) : (
                <ResponsiveContainer width="100%" height={180}>
                  <BarChart data={chartData}>
                    <CartesianGrid stroke="rgba(227,232,235,0.06)" />
                    <XAxis dataKey="name" tick={{ fill: '#8AA0A8', fontSize: 11 }} />
                    <YAxis allowDecimals={false} tick={{ fill: '#8AA0A8', fontSize: 11 }} />
                    <Tooltip
                      contentStyle={{
                        background: '#0B1010',
                        border: '1px solid rgba(227,232,235,0.12)',
                      }}
                    />
                    <Bar dataKey="value" fill="rgba(143,170,165,0.7)" />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
            <div className="docs-chart">
              <h3>Tasks by area</h3>
              <ResponsiveContainer width="100%" height={180}>
                <BarChart data={byArea}>
                  <CartesianGrid stroke="rgba(227,232,235,0.06)" />
                  <XAxis dataKey="name" tick={{ fill: '#8AA0A8', fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: '#8AA0A8', fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      background: '#0B1010',
                      border: '1px solid rgba(227,232,235,0.12)',
                    }}
                  />
                  <Bar dataKey="value" fill="rgba(168,152,120,0.65)" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>

          <div className="docs-dev-split">
            <ul className="docs-timeline">
              {entries.map((e, i) => (
                <li key={`${e.timestamp}-${e.task_id}-${i}`}>
                  <button type="button" onClick={() => setSelected(e)} className={selected?.task_id === e.task_id && selected?.timestamp === e.timestamp ? 'is-active' : ''}>
                    <time>{e.timestamp?.slice(0, 16)}</time>
                    <strong>{e.task_id}</strong>
                    <StatusBadge status={e.result} />
                    <span>{e.objective}</span>
                  </button>
                </li>
              ))}
            </ul>
            <aside className="docs-panel">
              {selected ? (
                <>
                  <h3>{selected.task_id}</h3>
                  <StatusBadge status={selected.result} />
                  <p>{selected.objective}</p>
                  <p className="docs-muted">
                    {selected.agent} · {selected.model || '—'}
                  </p>
                  {selected.changes?.length ? (
                    <>
                      <h4>Changes</h4>
                      <ul>
                        {selected.changes.map((c, i) => (
                          <li key={i}>{typeof c === 'string' ? c : JSON.stringify(c)}</li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                  {selected.verification?.length ? (
                    <>
                      <h4>Verification</h4>
                      <ul>
                        {selected.verification.map((v, i) => (
                          <li key={i}>
                            {typeof v === 'string'
                              ? v
                              : `${(v as { command?: string }).command}: ${(v as { result?: string }).result}`}
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                  {selected.failures?.length ? (
                    <>
                      <h4>What failed</h4>
                      <ul>
                        {selected.failures.map((f, i) => (
                          <li key={i}>{typeof f === 'string' ? f : JSON.stringify(f)}</li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                  {selected.lessons?.length ? (
                    <>
                      <h4>Lessons</h4>
                      <ul>
                        {selected.lessons.map((l, i) => (
                          <li key={i}>{typeof l === 'string' ? l : JSON.stringify(l)}</li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                  {selected.technical_debt?.length ? (
                    <>
                      <h4>Technical debt</h4>
                      <ul>
                        {selected.technical_debt.map((t, i) => (
                          <li key={i}>{typeof t === 'string' ? t : JSON.stringify(t)}</li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                  {selected.next_action && (
                    <>
                      <h4>Next</h4>
                      <p>{selected.next_action}</p>
                    </>
                  )}
                  <p className="docs-muted">Spec impact: {selected.spec_impact || 'NONE'}</p>
                </>
              ) : (
                <p className="docs-muted">Select a log entry.</p>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  )
}
