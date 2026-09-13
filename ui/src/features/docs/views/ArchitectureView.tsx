import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { ArchitectureGraph } from '../components/ArchitectureGraph'
import type { DocsBundle } from '../types'

export function ArchitectureView() {
  const bundle = useOutletContext<DocsBundle>()
  const [mode, setMode] = useState<'spec' | 'live'>('live')

  return (
    <div className="docs-view">
      <div className="docs-toolbar">
        <h2>Architecture</h2>
        <div className="docs-toggle" role="tablist">
          <button type="button" className={mode === 'spec' ? 'is-active' : ''} onClick={() => setMode('spec')}>
            SPEC
          </button>
          <button type="button" className={mode === 'live' ? 'is-active' : ''} onClick={() => setMode('live')}>
            LIVE
          </button>
        </div>
      </div>
      <p className="docs-muted">
        {mode === 'spec'
          ? 'Designed structure from SPEC.yaml'
          : 'IMPLEMENTATION STATE from CURRENT_STATE.json — not live runtime telemetry'}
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
