import { useTranslation } from 'react-i18next'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import type { DocsBundle } from '../types'

type Pkg = {
  name: string
  version?: string
  constraint?: string
  ecosystem: string
  section?: string
  kind?: string
  purpose?: string
}

export function PackagesView() {
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const [tab, setTab] = useState<'npm' | 'python'>('npm')

  const npm = (bundle.packages?.npm || []) as Pkg[]
  const python = (bundle.packages?.python || []) as Pkg[]
  const list = tab === 'npm' ? npm : python

  const grouped = useMemo(() => {
    const direct = list.filter((p) => !p.section || p.section === 'dependencies')
    const optional = list.filter(
      (p) => p.section === 'devDependencies' || p.kind === 'dev' || p.kind === 'optional',
    )
    return { direct, optional }
  }, [list])

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h1 tabIndex={-1} data-reading-heading>{t('reading.views.packages')}</h1>
        <div className="docs-toggle">
          <button type="button" className={tab === 'npm' ? 'is-active' : ''} onClick={() => setTab('npm')}>{t('reading.views.npm')}</button>
          <button type="button" className={tab === 'python' ? 'is-active' : ''} onClick={() => setTab('python')}>{t('reading.views.python')}</button>
        </div>
      </div>
      <p className="docs-muted">{t('reading.views.packageHint')}</p>
      {list.length === 0 ? (
        <p className="docs-empty">{t('reading.views.noPackages')}</p>
      ) : (
        <>
          <h3>{t('reading.views.direct')} ({grouped.direct.length})</h3>
          <ul className="docs-packages">
            {grouped.direct.map((p) => (
              <li key={p.name}>
                <strong>{p.name}</strong>
                <span>{p.version || p.constraint || '—'}</span>
                {p.purpose && <em>{p.purpose}</em>}
              </li>
            ))}
          </ul>
          {grouped.optional.length > 0 && (
            <>
              <h3 className="docs-mt">{t('reading.views.optional')} ({grouped.optional.length})</h3>
              <ul className="docs-packages">
                {grouped.optional.map((p) => (
                  <li key={p.name}>
                    <strong>{p.name}</strong>
                    <span>{p.version || p.constraint || '—'}</span>
                    {p.purpose && <em>{p.purpose}</em>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </div>
  )
}
