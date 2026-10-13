import { useTranslation } from 'react-i18next'
import { useReducedMotion } from 'framer-motion'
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

/**
 * Log history is not uniformly shaped.
 *
 * `verification` is a list of steps in 36 entries and a single prose sentence
 * in 17 others, while LogEntry declares it as an array. The panel trusted the
 * type and called .map() on it, so selecting any of those entries threw and
 * blanked the whole Development view — including every recent task, which sit
 * at the top of the timeline.
 *
 * Normalising on read is the right place to absorb that: LOG.jsonl is an
 * append-only record of what actually happened, and rewriting past entries to
 * suit a renderer would be editing history to fix a display bug.
 */
function asList(value: unknown): string[] {
  if (value === null || value === undefined) return []
  const items = Array.isArray(value) ? value : [value]
  return items
    .map((item) => {
      if (typeof item === 'string') return item
      if (item && typeof item === 'object') {
        const step = item as { command?: string; result?: string }
        if (step.command) return [step.command, step.result].filter(Boolean).join(': ')
      }
      return JSON.stringify(item)
    })
    .filter((text) => text.length > 0)
}

export function DevelopmentView() {
  const { t } = useTranslation('docs')
  const reduced = useReducedMotion()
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
        <h1 tabIndex={-1} data-reading-heading>{t('reading.views.development')}</h1>
        <div className="docs-toggle">
          {(['ALL', 'SUCCESS', 'PARTIAL', 'FAILED'] as Filter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? 'is-active' : ''} onClick={() => setFilter(f)}>
              {f}
            </button>
          ))}
        </div>
      </div>

      {!hasHistory ? (
        <p className="docs-empty">{t('reading.views.noHistory')}</p>
      ) : (
        <>
          <section className="docs-grid-2">
            <div className="docs-chart">
              <h3>{t('reading.views.results')}</h3>
              {chartData.length === 0 ? (
                <p className="docs-empty">{t('reading.views.noHistory')}</p>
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
                    <Bar dataKey="value" fill="var(--sai-sem-cognition-soft)" isAnimationActive={!reduced} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
            <div className="docs-chart">
              <h3>{t('reading.views.tasksByArea')}</h3>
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
                  <Bar dataKey="value" fill="var(--sai-sem-cognition-soft)" isAnimationActive={!reduced} />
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
                  {asList(selected.changes).length > 0 && (
                    <>
                      <h4>{t('reading.views.changes')}</h4>
                      <ul>
                        {asList(selected.changes).map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {asList(selected.verification).length > 0 && (
                    <>
                      <h4>{t('reading.views.verification')}</h4>
                      <ul>
                        {asList(selected.verification).map((v, i) => (
                          <li key={i}>{v}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {asList(selected.failures).length > 0 && (
                    <>
                      <h4>{t('reading.views.failed')}</h4>
                      <ul>
                        {asList(selected.failures).map((f, i) => (
                          <li key={i}>{f}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {asList(selected.lessons).length > 0 && (
                    <>
                      <h4>{t('reading.views.lessons')}</h4>
                      <ul>
                        {asList(selected.lessons).map((l, i) => (
                          <li key={i}>{l}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {asList(selected.technical_debt).length > 0 && (
                    <>
                      <h4>{t('reading.views.debt')}</h4>
                      <ul>
                        {asList(selected.technical_debt).map((t, i) => (
                          <li key={i}>{t}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {selected.next_action && (
                    <>
                      <h4>{t('reading.views.next')}</h4>
                      <p>{selected.next_action}</p>
                    </>
                  )}
                  <p className="docs-muted">{t('reading.views.specImpact')}: {selected.spec_impact || 'NONE'}</p>
                </>
              ) : (
                <p className="docs-muted">{t('reading.views.selectLog')}</p>
              )}
            </aside>
          </div>
        </>
      )}
    </div>
  )
}
