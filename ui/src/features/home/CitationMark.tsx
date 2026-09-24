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
  const markRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLSpanElement>(null)
  const panelId = useId()

  // RUNTIME-CHAT-003D a11y: focus enters the preview, Tab stays inside it,
  // Esc closes it and returns focus to the mark that opened it.
  const close = useCallback((refocus: boolean) => {
    setOpen(false)
    if (refocus) markRef.current?.focus()
  }, [])
  useEffect(() => {
    if (open) panelRef.current?.focus()
  }, [open])

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close(true)
      if (e.key !== 'Tab' || !panelRef.current) return
      const items = [panelRef.current, ...panelRef.current.querySelectorAll<HTMLElement>('a[href], button')]
      const i = items.indexOf(document.activeElement as HTMLElement)
      e.preventDefault()
      items[(i + (e.shiftKey ? -1 : 1) + items.length) % items.length].focus()
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, close])

  const toggle = useCallback(() => setOpen((v) => !v), [])

  const title = citation?.title || t('citation.unknownSource', '來源')
  const snippet = citation?.snippet || ''
  const url = citation?.url
  const origin = [
    citation?.provider ||
      (citation?.label ? String(citation.label) : t('citation.originKnowledge', 'Sai Knowledge')),
    // KNOWLEDGE-TRUST-001 / RUNTIME-CHAT-002: a fetched page is not a verified one.
    citation?.representation === 'ocr' || citation?.representation === 'vision_description'
      ? t(`citation.rep.${citation.representation}`)
      : citation?.source_label,
    // RUNTIME-CHAT-003C/D: an image's text or description is a model's reading of it.
    citation?.authority === 'MODEL_DERIVED' ? t('citation.modelDerived') : null,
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
        ref={markRef}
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
          ref={panelRef}
          tabIndex={-1}
        >
          <span className="sai-cite__title">{title}</span>
          {/* The runtime's title may already name the page (zh); never say it twice. */}
          {citation?.attachment && citation.page && !title.includes(`第 ${citation.page} 頁`) ? (
            <span className="sai-cite__meta">{t('citation.page', { page: citation.page })}</span>
          ) : null}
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
