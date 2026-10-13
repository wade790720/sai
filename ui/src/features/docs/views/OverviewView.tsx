import { useTranslation } from 'react-i18next'
import { useOutletContext, useSearchParams } from 'react-router-dom'
import { ReadingOverview } from '../ReadingOverview'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'
import { AnimatedLoop } from '../components/AnimatedLoop'

export function OverviewView() {
  const [params] = useSearchParams()
  return params.get('view') === 'system' ? <SystemOverview /> : <ReadingOverview />
}

function SystemOverview() {
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const recent = bundle.log.slice(0, 5)
  const systems = Object.entries(bundle.state.systems)

  return (
    <div className="docs-view"><h1 tabIndex={-1} data-reading-heading>{t('reading.fullOverview')}</h1>
      <section className="docs-hero">
        <h2>
          {bundle.spec.system.name} v{bundle.spec.system.version}
        </h2>
        <p>{bundle.spec.identity?.mission || bundle.state.phase}</p>
        <div className="docs-chain">
          <span>SPEC</span>
          <em>→</em>
          <span>IMPLEMENTATION</span>
          <em>→</em>
          <span>HISTORY</span>
          <em>→</em>
          <span>LEARNING</span>
          <em>→</em>
          <span>SPEC EVOLUTION</span>
        </div>
      </section>

      <section className="docs-grid-2">
        <div>
          <h3>{t('reading.views.systemStatus')}</h3>
          <ul className="docs-kv">
            {systems.slice(0, 10).map(([id, meta]) => (
              <li key={id}>
                <span>{id}</span>
                <StatusBadge status={meta.status} />
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>{t('reading.views.universes')}</h3>
          <ul className="docs-kv">
            {Object.entries(bundle.state.universes).map(([id, meta]) => (
              <li key={id}>
                <span>{id}</span>
                <StatusBadge status={typeof meta === 'string' ? meta : meta.status} />
              </li>
            ))}
          </ul>
          <h3 className="docs-mt">{t('reading.views.learning')}</h3>
          <p className="docs-stat">
            {bundle.lessons.length} lessons · {bundle.log_counts.FAILED || 0} failed ·{' '}
            {bundle.log_counts.SUCCESS || 0} success
          </p>
        </div>
      </section>

      <section className="docs-grid-2">
        <div>
          <h3>{t('reading.views.loop')}</h3>
          <AnimatedLoop stages={bundle.spec.cognitive_loop} />
        </div>
        <div>
          <h3>{t('reading.views.recent')}</h3>
          <ul className="docs-timeline-mini">
            {recent.map((e, i) => (
              <li key={`${e.timestamp}-${e.task_id}-${i}`}>
                <strong>{e.task_id}</strong>
                <StatusBadge status={e.result} />
                <span>{e.objective}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  )
}
