import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Citation } from '../../lib/runtimeApi'

/**
 * Compact claim-level citation mark (RUNTIME-CHAT-001 / 001.1).
 *
 * Visually secondary and line-aligned with body text (not a raised math
 * superscript). Click / Enter opens a small source preview. Never shows
 * raw SOURCE | syntax.
 */

export function CitationMark({
  citation,
  n,
}: {
  citation?: Citation
  n: string
}) {
  const { t } = useTranslation('home')
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLSpanElement>(null)
  const panelId = useId()

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const toggle = useCallback(() => setOpen((v) => !v), [])

  const title = citation?.title || t('citation.unknownSource', '來源')
  const snippet = citation?.snippet || ''
  const url = citation?.url
  const origin = [
    citation?.provider ||
      (citation?.label ? String(citation.label) : t('citation.originKnowledge', 'Sai Knowledge')),
    // KNOWLEDGE-TRUST-001 / RUNTIME-CHAT-002: a fetched page is not a verified one.
    citation?.source_label,
  ]
    .filter(Boolean)
    .join(' · ')

  // YouTube without a verified timestamp: open the video URL as-is.
  // Never invent ?t= from absent provenance.
  const safeUrl =
    url && /^(https?:)/i.test(url) ? url : undefined

  return (
    <span className="sai-cite" ref={rootRef}>
      <button
        type="button"
        className={`sai-cite__mark${open ? ' is-open' : ''}`}
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={t('citation.markLabel', { n, title, defaultValue: `來源 ${n}：${title}` })}
        onClick={toggle}
      >
        [{n}]
      </button>
      {open && (
        <span
          className="sai-cite__panel"
          id={panelId}
          role="dialog"
          aria-label={title}
        >
          <span className="sai-cite__title">{title}</span>
          {snippet ? <span className="sai-cite__snippet">「{snippet}」</span> : null}
          <span className="sai-cite__meta">
            {t('citation.origin', '來源')}：{origin}
          </span>
          {safeUrl ? (
            <a
              className="sai-cite__open"
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer nofollow"
            >
              {t('citation.openSource', '查看來源')} ↗
            </a>
          ) : null}
        </span>
      )}
    </span>
  )
}
