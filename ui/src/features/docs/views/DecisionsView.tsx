import { useReadingChoice } from '../useReadingChoice'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'
import { useTranslation } from 'react-i18next'
import { useDocsSourceActions } from '../docsLinks'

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
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const list = listDecisions(bundle)
  const [selected, setSelected] = useReadingChoice('decision', list[0]?.id ?? '')

  const decision = list.find((d) => d.id === selected)
  // Dev portal only: open DECISIONS.json at the selected ADR.
  const sourceActions = useDocsSourceActions()
  const adrLine = bundle.sources?.['docs/source/DECISIONS.json']?.headings.find((h) => h.title === decision?.id)?.line

  return (
    <div className="docs-view">
      <h1 tabIndex={-1} data-reading-heading>{t('reading.decisionsHeading')}</h1>
      {list.length === 0 ? (
        <p className="docs-empty">{t('reading.emptyDecisions')}</p>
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
                  {sourceActions && adrLine ? sourceActions({ source_path: 'docs/source/DECISIONS.json', line: adrLine }) : null}
                </h3>
                <StatusBadge status={decision.status} />
                {decision.context && (
                  <>
                    <h4>{t('reading.context')}</h4>
                    <p>{decision.context}</p>
                  </>
                )}
                {decision.decision && (
                  <>
                    <h4>{t('reading.decision')}</h4>
                    <p>{decision.decision}</p>
                  </>
                )}
                {decision.reason && (
                  <>
                    <h4>{t('reading.reason')}</h4>
                    <p>{decision.reason}</p>
                  </>
                )}
                {decision.consequences && (
                  <>
                    <h4>{t('reading.consequences')}</h4>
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
