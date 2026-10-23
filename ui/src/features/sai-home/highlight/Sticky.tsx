import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import {
  RuntimeHttpError,
  runtimeCreateHighlight,
  runtimeSuggestHighlight,
  type Excerpt,
  type ExcerptIntent,
  type HighlightDraft,
  type HighlightSuggestion,
} from '../../../lib/runtimeApi'
import { useToast } from '../shell/Toast'
import { useHighlights, type ConceptOption } from './HighlightStore'

const INTENTS: ExcerptIntent[] = ['INSIGHT', 'DISAGREE', 'QUESTION', 'APPLY']

export interface PendingHighlight { messageId: string; start: number; end: number; quote: string; rect: DOMRect }

/** Measure the note, then put it above or below the rect; if neither fits, beside it. Always fully on screen. */
function usePlacement(rect: DOMRect, w: number) {
  const ref = useRef<HTMLDivElement>(null)
  // Hidden until measured, so it never flashes in the wrong place.
  const [style, setStyle] = useState<CSSProperties>({ left: rect.left, top: rect.bottom, visibility: 'hidden' })
  useLayoutEffect(() => {
    const fit = () => {
      const h = ref.current?.offsetHeight ?? 300
      const vw = window.innerWidth, vh = window.innerHeight, gap = 14
      const cx = Math.min(Math.max(12, rect.left + rect.width / 2 - w / 2), vw - w - 12)
      if (rect.top - gap - h >= 12) setStyle({ left: cx, top: rect.top - gap - h })
      else if (rect.bottom + gap + h <= vh - 12) setStyle({ left: cx, top: rect.bottom + gap })
      else {
        const side = rect.left - gap - w >= 12 ? rect.left - gap - w : Math.min(rect.right + gap, vw - w - 12)
        setStyle({ left: side, top: Math.min(Math.max(12, rect.top + rect.height / 2 - h / 2), vh - h - 12) })
      }
    }
    fit()
    // The note grows when Sai's suggestions arrive; re-fit so it never runs off screen.
    const ro = new ResizeObserver(fit)
    if (ref.current) ro.observe(ref.current)
    return () => ro.disconnect()
  }, [rect, w])
  return { ref, style }
}

/** The filing options: Unfiled, the person's Concepts, and Sai's suggestion if it is not one of them. */
function conceptOptions(concepts: ConceptOption[], extra: { id: string; label: string } | null) {
  return extra && !concepts.some((c) => c.id === extra.id) ? [extra, ...concepts] : concepts
}

/**
 * The sticky note that opens on a selection (plan §2.3). The quote, the note
 * and the intent are the person's; the filing and the links are Sai's
 * suggestions, drawn dashed and removable. Without a strong link Sai shows nothing.
 */
export function StickyEditor({ pending, anchor, source, refused, onSaved, onCancel }: {
  pending: PendingHighlight
  /** Builds the anchor for this selection: chat (M2) or video (M5). */
  anchor: () => Promise<HighlightDraft['anchor']>
  /** The conversation's title, shown in the header. */
  source?: string
  /** What to say when the runtime refuses the selection (default: the chat wording). */
  refused?: string
  onSaved: (ex: Excerpt, from: DOMRect | null) => void
  onCancel: () => void
}) {
  const { t } = useTranslation('saiHighlight')
  const toast = useToast()
  const { concepts } = useHighlights()
  const [note, setNote] = useState('')
  const [intent, setIntent] = useState<ExcerptIntent>('INSIGHT')
  const [suggestion, setSuggestion] = useState<HighlightSuggestion | null>(null)
  // undefined: follow Sai's suggestion; null: the person chose Unfiled.
  const [chosen, setChosen] = useState<string | null | undefined>(undefined)
  const [dropped, setDropped] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const { ref, style } = usePlacement(pending.rect, 360)
  const noteRef = useRef<HTMLTextAreaElement>(null)
  // The caller hands a new function every render; the suggestion must not re-ask for that.
  const anchorRef = useRef(anchor)
  useEffect(() => { anchorRef.current = anchor })

  // autoFocus fails here: the note starts hidden while it measures its place. Focus once it is visible.
  useEffect(() => {
    const id = requestAnimationFrame(() => noteRef.current?.focus())
    return () => cancelAnimationFrame(id)
  }, [])

  // Writes nothing. Re-asked when the note settles, because the note is part of the match.
  useEffect(() => {
    let alive = true
    const id = window.setTimeout(async () => {
      try {
        const s = await runtimeSuggestHighlight({ quote: pending.quote, note: note.trim(), intent, anchor: await anchorRef.current() })
        if (alive) setSuggestion(s)
      } catch {
        if (alive) setSuggestion({ filing: null, links: [] })
      }
    }, note ? 600 : 0)
    return () => {
      alive = false
      window.clearTimeout(id)
    }
  }, [note, intent, pending])

  const suggested = suggestion?.filing?.concept_ref ?? null
  const filing = chosen === undefined ? suggested : chosen
  const links = (suggestion?.links ?? []).filter((l) => !dropped.includes(l.excerpt_id))
  const options = conceptOptions(concepts, suggestion?.filing ? { id: suggestion.filing.concept_ref, label: suggestion.filing.label } : null)

  const save = async () => {
    if (saving) return
    setSaving(true)
    try {
      const ex = await runtimeCreateHighlight({
        quote: pending.quote,
        note: note.trim(),
        intent,
        anchor: await anchorRef.current(),
        filing_ref: filing,
        filing_origin: filing !== null && filing === suggested ? 'SAI_ACCEPTED' : 'USER',
        link_ids: links.map((l) => l.excerpt_id),
      })
      onSaved(ex, ref.current?.getBoundingClientRect() ?? null)
    } catch (err) {
      // The note stays open with what the person wrote; nothing is lost.
      const isRefused = err instanceof RuntimeHttpError && err.status >= 400 && err.status < 500
      toast(isRefused ? refused ?? t('error.refused') : t('error.save'))
      setSaving(false)
    }
  }

  return (
    <div
      ref={ref}
      className="sn-hl-sticky"
      style={style}
      role="dialog"
      aria-label={t('editor.label')}
      onMouseDown={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onCancel()
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void save()
      }}
    >
      <div className="s-head">
        <span className={`s-dot i-${intent.toLowerCase()}`} aria-hidden />
        {t('editor.title')}
        {source && <em>{source}</em>}
        <button type="button" onClick={onCancel} aria-label={t('editor.cancel')}>×</button>
      </div>
      <blockquote>{pending.quote}</blockquote>
      <textarea ref={noteRef} value={note} maxLength={2000} rows={2} onChange={(e) => setNote(e.target.value)} placeholder={t('editor.notePlaceholder')} aria-label={t('editor.note')} />
      <div className="s-intents" role="radiogroup" aria-label={t('editor.intent')}>
        {INTENTS.map((i) => (
          <button key={i} type="button" role="radio" aria-checked={intent === i} className={`i-${i.toLowerCase()}${intent === i ? ' on' : ''}`} onClick={() => setIntent(i)}>
            <i aria-hidden />
            {t(`intent.${i}`)}
          </button>
        ))}
      </div>

      {links.length > 0 && (
        <div className="s-links">
          {links.map((l) => (
            <div key={l.excerpt_id} className="sn-hl-sai">
              <span className="v-kind">{t('links.kind')}</span>
              <p>“{l.quote}”</p>
              <button type="button" className="x" aria-label={t('links.remove')} title={t('links.remove')} onClick={() => setDropped((d) => [...d, l.excerpt_id])}>×</button>
            </div>
          ))}
        </div>
      )}

      <label className="s-file">
        <span>{t('filing.label')}</span>
        <select value={filing ?? ''} onChange={(e) => setChosen(e.target.value || null)}>
          <option value="">{t('filing.unfiled')}</option>
          {options.map((c) => (
            <option key={c.id} value={c.id}>{c.id === suggested ? t('filing.suggested', { label: c.label }) : c.label}</option>
          ))}
        </select>
      </label>
      {suggested !== null && filing === suggested && <p className="s-why">{t('filing.saiNote')}</p>}

      <div className="s-actions">
        <button type="button" className="ghost" onClick={onCancel}>{t('editor.cancel')}</button>
        <button type="button" className="primary" onClick={() => void save()} disabled={saving}>{t(saving ? 'editor.saving' : 'editor.save')}</button>
      </div>
    </div>
  )
}

/** Read-only note over a saved highlight (hover on its mark or pin). */
export function StickyPeek({ ex, rect, onOpen, onEnter, onLeave }: {
  ex: Excerpt; rect: DOMRect; onOpen: () => void; onEnter: () => void; onLeave: () => void
}) {
  const { t, i18n } = useTranslation('saiHighlight')
  const { ref, style } = usePlacement(rect, 300)
  return (
    <div ref={ref} className="sn-hl-sticky view" style={style} onMouseEnter={onEnter} onMouseLeave={onLeave} onMouseDown={(e) => e.stopPropagation()}>
      <div className="s-head">
        <span className={`s-dot i-${ex.intent.toLowerCase()}`} aria-hidden />
        {t(`intent.${ex.intent}`)}
        <em>{new Date(ex.created_at).toLocaleDateString(i18n.language)}</em>
      </div>
      {ex.note ? <p className="s-note">{ex.note}</p> : <p className="s-note empty">{t('peek.noNote')}</p>}
      <p className="s-filed">{ex.filing.concept_ref ? t('peek.filed', { label: ex.filing.label || t('filing.unknown') }) : t('filing.unfiled')}</p>
      <div className="s-actions">
        <button type="button" className="primary" onClick={onOpen}>{t('peek.open')}</button>
      </div>
    </div>
  )
}
