import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'
import { StatusBadge } from '../components/StatusBadge'
import { useTranslation } from 'react-i18next'
import { useReadingChoice } from '../useReadingChoice'

export function SpecView() {
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const [selected, setSelected] = useReadingChoice('principle', bundle.spec.principles[0]?.id ?? '')
  const principle = bundle.spec.principles.find((p) => p.id === selected)
  const [showSource, setShowSource] = useState(false)

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h1 tabIndex={-1} data-reading-heading>{t('reading.specHeading')}</h1>
        <button type="button" className="docs-ghost" onClick={() => setShowSource((s) => !s)}>
          {showSource ? t('reading.hideSource') : t('reading.viewSource')}
        </button>
      </div>
      {showSource ? (
        <pre className="docs-source" tabIndex={0}>{JSON.stringify(bundle.spec, null, 2)}</pre>
      ) : (
        <div className="docs-grid-2">
          <ul className="docs-list">
            {bundle.spec.principles.map((p) => (
              <li key={p.id}>
                <button type="button" className={selected === p.id ? 'is-active' : ''} onClick={() => setSelected(p.id)}>
                  {p.title}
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
            <h4 className="docs-mt">{t('reading.coreModules')}</h4>
            <div className="docs-chips">
              {bundle.spec.core_modules.map((m) => (
                <span key={m.id}>{m.title}</span>
              ))}
            </div>
            <h4 className="docs-mt">{t('reading.permissions')}</h4>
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
