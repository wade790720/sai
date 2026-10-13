import { useMemo } from 'react'
import { useReadingChoice } from '../useReadingChoice'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'
import { useTranslation } from 'react-i18next'
import { formatStatus } from '../../../i18n/formatters'

const FILTERS = ['ALL', 'verified', 'partial', 'mock', 'broken', 'planned', 'not-implemented'] as const

export function StateView() {
  const { t } = useTranslation('docs')
  const { t: commonT } = useTranslation('common')
  const bundle = useOutletContext<DocsBundle>()
  const [filter, setFilter] = useReadingChoice<(typeof FILTERS)[number]>('state-filter', 'ALL')

  const systems = useMemo(() => {
    const entries = Object.entries(bundle.state.systems)
    if (filter === 'ALL') return entries
    return entries.filter(([, m]) => m.status === filter)
  }, [bundle.state.systems, filter])

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h1 tabIndex={-1} data-reading-heading>{t('reading.stateHeading')}</h1>
        <div className="docs-toggle docs-toggle--wrap">
          {FILTERS.map((f) => (
            <button key={f} type="button" className={filter === f ? 'is-active' : ''} onClick={() => setFilter(f)}>
              {f === 'ALL' ? t('reading.all') : formatStatus(f, commonT)}
            </button>
          ))}
        </div>
      </div>
      <p className="docs-muted">
        {t('reading.stateSnapshot', { date: bundle.state.last_updated })}
      </p>
      <ul className="docs-kv docs-kv--tall">
        {systems.map(([id, meta]) => (
          <li key={id}>
            <details><summary><strong>{id}</strong><StatusBadge status={meta.status} /></summary>{meta.note && <p>{meta.note}</p>}</details>
          </li>
        ))}
      </ul>
      {bundle.state.next_priorities?.length ? (
        <>
          <h3 className="docs-mt">{t('reading.nextPriorities')}</h3>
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
