/**
 * Secure Mermaid renderer for Living Docs handbook.
 * One broken diagram must not take down the page.
 */
import { useEffect, useId, useState } from 'react'

type MermaidApi = {
  initialize: (config: Record<string, unknown>) => void
  render: (id: string, text: string) => Promise<{ svg: string }>
}

let mermaidInit: Promise<MermaidApi> | null = null

function loadMermaid(): Promise<MermaidApi> {
  if (!mermaidInit) {
    mermaidInit = import('mermaid').then((mod) => {
      const mermaid = mod.default as MermaidApi
      // Initialize once — avoid re-init thrash across diagrams / route changes
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        theme: 'dark',
        flowchart: {
          htmlLabels: false,
          curve: 'basis',
        },
        themeVariables: {
          // Quiet docs look — align with Sai docs dark surface, not neon chrome
          primaryColor: '#12201f',
          primaryTextColor: '#d5dee2',
          primaryBorderColor: '#3d5c58',
          lineColor: '#7f9a94',
          secondaryColor: '#0d1414',
          tertiaryColor: '#16201f',
          background: '#080b0b',
          mainBkg: '#12201f',
          nodeBorder: '#3d5c58',
          clusterBkg: '#0d1414',
          titleColor: '#c5d0d4',
          edgeLabelBackground: '#0d1414',
          fontFamily: 'ui-sans-serif, system-ui, sans-serif',
        },
      })
      return mermaid
    })
  }
  return mermaidInit
}

export function MermaidDiagram({ source }: { source: string }) {
  const reactId = useId().replace(/:/g, '')
  const [svg, setSvg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sourceOpen, setSourceOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    setSvg(null)
    setError(null)

    void (async () => {
      try {
        const mermaid = await loadMermaid()
        // Unique render id per mount (mermaid mutates DOM by id)
        const renderId = `sai-mmd-${reactId}-${Math.random().toString(36).slice(2, 9)}`
        const result = await mermaid.render(renderId, source)
        if (!cancelled) {
          setSvg(result.svg)
          setError(null)
        }
      } catch (err) {
        if (!cancelled) {
          setSvg(null)
          setError(err instanceof Error ? err.message : 'Diagram rendering failed')
          setSourceOpen(true)
        }
      }
    })()

    return () => {
      cancelled = true
    }
  }, [source, reactId])

  return (
    <figure className="handbook-mermaid">
      {svg && !error ? (
        <div
          className="handbook-mermaid__svg"
          // SVG comes from Mermaid with securityLevel: 'strict'
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      ) : null}

      {error ? (
        <div className="handbook-mermaid__fail" role="alert">
          <strong>Diagram rendering failed</strong>
          <span>{error}</span>
        </div>
      ) : null}

      {!svg && !error ? (
        <p className="handbook-mermaid__loading">Rendering diagram…</p>
      ) : null}

      <details
        className="handbook-mermaid__source"
        open={sourceOpen || Boolean(error)}
        onToggle={(e) => setSourceOpen((e.target as HTMLDetailsElement).open)}
      >
        <summary>{error ? 'Show Mermaid source' : 'Mermaid source'}</summary>
        <pre className="handbook-mermaid-fallback">
          <code className="language-mermaid">{source}</code>
        </pre>
      </details>
    </figure>
  )
}
