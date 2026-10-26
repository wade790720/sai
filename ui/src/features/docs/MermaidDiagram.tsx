/**
 * Secure Mermaid renderer for Living Docs handbook.
 * One broken diagram must not take down the page.
 */
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'

type MermaidApi = {
  initialize: (config: Record<string, unknown>) => void
  render: (id: string, text: string) => Promise<{ svg: string }>
}

let mermaidInit: Promise<MermaidApi> | null = null

function loadMermaid(): Promise<MermaidApi> {
  if (!mermaidInit) {
    mermaidInit = import('mermaid').then((mod) => {
      const mermaid = mod.default as MermaidApi
      const styles = getComputedStyle(document.querySelector('.sai-product-surface') || document.documentElement)
      const token = (name: string) => styles.getPropertyValue(name).trim()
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
          primaryColor: token('--sai-bg'),
          primaryTextColor: token('--sai-text'),
          primaryBorderColor: token('--sai-muted'),
          lineColor: token('--sai-text-secondary'),
          secondaryColor: token('--sai-bg'),
          tertiaryColor: token('--sai-bg'),
          background: token('--sai-bg'),
          mainBkg: token('--sai-bg'),
          nodeBorder: token('--sai-muted'),
          clusterBkg: token('--sai-bg'),
          titleColor: token('--sai-text'),
          edgeLabelBackground: token('--sai-bg'),
          fontFamily: token('--sai-font'),
        },
      })
      return mermaid
    })
  }
  return mermaidInit
}

export function MermaidDiagram({ source }: { source: string }) {
  const { t } = useTranslation('docs')
  const reactId = useId().replace(/:/g, '')
  const [rendered, setRendered] = useState<{ source: string; svg: string | null; error: string | null }>({ source, svg: null, error: null })
  const svg = rendered.source === source ? rendered.svg : null
  const error = rendered.source === source ? rendered.error : null
  const [sourceOpen, setSourceOpen] = useState(false)

  useEffect(() => {
    let cancelled = false

    void (async () => {
      try {
        const mermaid = await loadMermaid()
        // Unique render id per mount (mermaid mutates DOM by id)
        const renderId = `sai-mmd-${reactId}-${Math.random().toString(36).slice(2, 9)}`
        const result = await mermaid.render(renderId, source)
        if (!cancelled) {
          setRendered({ source, svg: result.svg, error: null })
        }
      } catch (err) {
        if (!cancelled) {
          setRendered({ source, svg: null, error: err instanceof Error ? err.message : 'Diagram rendering failed' })
          setSourceOpen(true)
        }
      }
    })()

    return () => {
      cancelled = true
    }
  }, [source, reactId])

  // Keep a wide diagram at its drawn size and let it scroll sideways; shrinking it to the column made the text unreadable.
  const natural = svg ? Number(/viewBox="[-\d.]+ [-\d.]+ ([\d.]+)/.exec(svg)?.[1] ?? 0) : 0
  return (
    <figure className="handbook-mermaid">
      {svg && !error ? (
        <div className="handbook-mermaid__svg">
          <div
            style={natural > 0 ? { minWidth: `${Math.min(Math.ceil(natural), 2400)}px` } : undefined}
            // SVG comes from Mermaid with securityLevel: 'strict'
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        </div>
      ) : null}

      {error ? (
        <div className="handbook-mermaid__fail" role="alert">
          <strong>{t('reading.diagramFailed')}</strong>
          <span>{error}</span>
        </div>
      ) : null}

      {!svg && !error ? (
        <p className="handbook-mermaid__loading" role="status">{t('reading.diagramLoading')}</p>
      ) : null}

      <details
        className="handbook-mermaid__source"
        open={sourceOpen || Boolean(error)}
        onToggle={(e) => setSourceOpen((e.target as HTMLDetailsElement).open)}
      >
        <summary>{t('reading.diagramSource')}</summary>
        <pre className="handbook-mermaid-fallback" tabIndex={0}>
          <code className="language-mermaid">{source}</code>
        </pre>
      </details>
    </figure>
  )
}
