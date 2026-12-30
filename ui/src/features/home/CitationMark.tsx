import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from '../../components/Link'
import type { Citation } from '../../lib/runtimeApi'
import { useCitationRoute, useCitationTitle } from './citationTitle'

/** The labels of `source_label_for` in sai/runtime/epistemics.py. Every stored answer holds them in Chinese. */
const SOURCE_LABELS: Record<string, string> = {
  你儲存的筆記: 'note',
  模型轉錄: 'transcribed',
  使用者提供: 'supplied',
  已驗證來源: 'verified',
  未驗證來源: 'unverified',
}

/** RUNTIME-CHAT-001 / 001.1: on the text line, not a superscript, and never raw SOURCE | syntax. */
export function CitationMark({
  citation,
  n,
  face,
}: {
  citation?: Citation
  n: string
  face?: string
}) {
  const { t, i18n } = useTranslation('home')
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLSpanElement>(null)
  const markRef = useRef<HTMLSpanElement>(null)
  const panelRef = useRef<HTMLSpanElement>(null)
  const panelId = useId()
  // RUNTIME-CHAT-001.1: a mark near the right edge or the first line pushed the preview out of its clipping box.
  const [place, setPlace] = useState<{ dx: number; below: boolean } | null>(null)
  useLayoutEffect(() => {
    const panel = panelRef.current
    if (!open || !panel) return setPlace(null)
    const box = clipBox(panel)
    const r = panel.getBoundingClientRect()
    const dx = Math.max(box.left + 8 - r.left, Math.min(0, box.right - 8 - r.right))
    setPlace({ dx, below: r.top < box.top + 8 })
  }, [open])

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
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  // The focus is in the card while it is open, so its keys are read here and Escape does not reach the panel around it.
  const onKey = (e: KeyboardEvent) => {
    if (!open || !panelRef.current) return
    if (e.key === 'Escape') {
      e.stopPropagation()
      close(true)
    }
    if (e.key !== 'Tab') return
    const items = [panelRef.current, ...panelRef.current.querySelectorAll<HTMLElement>('a[href], button')]
    const i = items.indexOf(document.activeElement as HTMLElement)
    e.preventDefault()
    items[(i + (e.shiftKey ? -1 : 1) + items.length) % items.length].focus()
  }

  const toggle = useCallback(() => setOpen((v) => !v), [])

  const titleOf = useCitationTitle()
  const title = (citation && titleOf(citation)) || t('citation.unknownSource', '來源')
  const snippet = citation?.snippet || ''
  const named = (key: string) => (i18n.exists(`home:citation.${key}`) ? t(`citation.${key}`) : null)
  const routeOf = useCitationRoute()
  const route = citation ? routeOf(citation) : null
  const url = citation?.url
  const origin = [
    // An old answer can hold a kind of source here, such as OTHER. It has no name in the locale and is left out.
    named(`provider.${citation?.provider}`),
    named(`type.${citation?.source_type}`),
    // KNOWLEDGE-TRUST-001 / RUNTIME-CHAT-002: a fetched page is not a verified one.
    citation?.representation === 'ocr' || citation?.representation === 'vision_description'
      ? t(`citation.rep.${citation.representation}`)
      : named(`sourceLabel.${SOURCE_LABELS[citation?.source_label ?? '']}`),
    // RUNTIME-CHAT-003C/D: an image's text or description is a model's reading of it.
    citation?.authority === 'MODEL_DERIVED' ? t('citation.modelDerived') : null,
  ]
    .filter(Boolean)
    .join(' · ') || t('citation.originKnowledge', 'Sai Knowledge')

  const safeUrl =
    url && /^(https?:)/i.test(url) ? url : undefined

  return (
    <span className="sai-cite" role="presentation" ref={rootRef} onKeyDown={onKey}>
      {/* Not a native button: CSS breaks lines around an atomic inline as it does around U+FFFC, so the mark could wrap alone (001.1). */}
      <span
        role="button"
        tabIndex={0}
        ref={markRef}
        className={`sai-cite__mark${open ? ' is-open' : ''}`}
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={n ? t('citation.markLabel', { n, title, defaultValue: `來源 ${n}：${title}` }) : face || title}
        onClick={toggle}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            toggle()
          }
        }}
      >
        {face ?? `[${n}]`}
      </span>
      {open && (
        <span
          className={`sai-cite__panel${place?.below ? ' is-below' : ''}`}
          style={place?.dx ? { left: place.dx } : undefined}
          id={panelId}
          role="dialog"
          aria-label={title}
          ref={panelRef}
          tabIndex={-1}
        >
          <span className="sai-cite__title">{title}</span>
          {snippet ? <span className="sai-cite__snippet">
            {citation?.read_status === 'METADATA_ONLY' ? t('citation.titleOnly') : t('saiChat:relate.quote', { text: snippet })}
          </span> : null}
          <span className="sai-cite__meta">
            {t('citation.origin', { origin })}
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
          ) : route ? (
            <Link data-go={route}>{t('citation.openSource', '查看來源')}</Link>
          ) : null}
        </span>
      )}
    </span>
  )
}

function clipBox(el: HTMLElement): { left: number; top: number; right: number } {
  let r = { left: 0, top: 0, right: window.innerWidth }
  for (let p = el.parentElement; p; p = p.parentElement) {
    const s = getComputedStyle(p)
    if (/auto|scroll|hidden|clip/.test(s.overflowX + s.overflowY)) {
      const b = p.getBoundingClientRect()
      r = { left: Math.max(b.left, 0), top: Math.max(b.top, 0), right: Math.min(b.right, window.innerWidth) }
      break
    }
  }
  return r
}
