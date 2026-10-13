import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { ArchitectureGraph } from '../components/ArchitectureGraph'
import type { DocsBundle } from '../types'
import { useTranslation } from 'react-i18next'

export function ArchitectureView() {
  const { t } = useTranslation('docs')
  const bundle = useOutletContext<DocsBundle>()
  const [mode, setMode] = useState<'spec' | 'live'>('live')

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h1 tabIndex={-1} data-reading-heading>{t('reading.architecture')}</h1>
        <div className="docs-toggle" aria-label={t('reading.architecture')}>
          <button type="button" aria-pressed={mode === 'spec'} className={mode === 'spec' ? 'is-active' : ''} onClick={() => setMode('spec')}>
            SPEC
          </button>
          <button type="button" aria-pressed={mode === 'live'} className={mode === 'live' ? 'is-active' : ''} onClick={() => setMode('live')}>
            CURRENT_STATE
          </button>
        </div>
      </div>
      <p className="docs-muted">
        {mode === 'spec'
          ? t('reading.designed')
          : t('reading.implemented')}
      </p>
      <ArchitectureGraph bundle={bundle} mode={mode} />
      <p className="docs-muted docs-mt">
        Polished HTML exports can be produced with Archify (
        <a href="https://github.com/tt-a1i/archify" target="_blank" rel="noreferrer">
          tt-a1i/archify
        </a>
        ). Interactive in-app map uses @xyflow/react.
      </p>
    </div>
  )
}
