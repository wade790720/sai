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
  const { t, i18n } = useTranslation('saiHighlight')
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
      <div className="s-maps">{t('editor.becomes', { maps: t(`maps.${intent}`) })}</div>

      {/* Sai's voice: the person's own earlier highlights (solid), or nothing at all. */}
      {suggestion && (
        <div className="s-voice">
          {!suggestion.filing && !suggestion.links.length && <div className="v-quiet">{t('voice.quiet')}</div>}
          {links.map((l) => (
            <div key={l.excerpt_id} className="v-grounded">
              <span className="v-kind">{l.created_at ? t('links.groundedOn', { date: new Date(l.created_at).toLocaleDateString(i18n.language) }) : t('links.grounded')}</span>
              <p>“{l.quote}”</p>
              {l.note && <span className="v-src">{t('links.youWrote', { note: l.note })}</span>}
              <button type="button" className="x" aria-label={t('links.remove')} title={t('links.remove')} onClick={() => setDropped((d) => [...d, l.excerpt_id])}>×</button>
            </div>
          ))}
        </div>
      )}

      <label className="s-file">
        <span>{t('filing.label')}</span>
        <select value={filing ?? ''} onChange={(e) => setChosen(e.target.value || null)}>
          <option value="">{t('filing.unfiledLater')}</option>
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

/**
 * A saved highlight, opened from its mark or pin: a sticky note next to the mark,
 * not a side panel. The note, filing, Sai's links and Delete work in place.
 */
export function StickyView({ ex, rect, onClose }: { ex: Excerpt; rect: DOMRect; onClose: () => void }) {
  const { t, i18n } = useTranslation('saiHighlight')
  const { items, concepts, patch, remove, inspect, openSource } = useHighlights()
  const { ref, style } = usePlacement(rect, 320)
  const [note, setNote] = useState(ex.note)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const links = ex.links.filter((l) => l.status !== 'REJECTED')
  const options = conceptOptions(concepts, ex.filing.concept_ref ? { id: ex.filing.concept_ref, label: ex.filing.label || t('filing.unknown') } : null)
  // Opened from a mark, so it is usually on screen already; then "Open at source" has nothing to do.
  const offScreen = rect.bottom < 0 || rect.top > window.innerHeight
  const run = async (fn: () => Promise<boolean>) => {
    setBusy(true)
    await fn()
    setBusy(false)
  }
  const onCloseRef = useRef(onClose)
  useEffect(() => { onCloseRef.current = onClose })
  const back = useRef<HTMLElement | null>(null)
  const dismiss = () => {
    onClose()
    if (back.current?.isConnected) back.current.focus()
  }

  useEffect(() => {
    // Focus moves in on open; Esc and × give it back. A click or scroll outside just closes.
    back.current = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null
    const raf = requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>('.s-close')?.focus())
    const outside = (e: Event) => { if (!ref.current?.contains(e.target as Node)) onCloseRef.current() }
    const opts = { capture: true, passive: true }
    document.addEventListener('pointerdown', outside, opts)
    document.addEventListener('wheel', outside, opts)
    document.addEventListener('touchmove', outside, opts)
    return () => {
      cancelAnimationFrame(raf)
      document.removeEventListener('pointerdown', outside, opts)
      document.removeEventListener('wheel', outside, opts)
      document.removeEventListener('touchmove', outside, opts)
    }
  }, [ref])

  return (
    <div
      ref={ref}
      className="sn-hl-sticky view"
      style={style}
      role="dialog"
      aria-label={t('inspector.label')}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        dismiss()
      }}
    >
      <div className="s-head">
        <span className={`s-dot i-${ex.intent.toLowerCase()}`} aria-hidden />
        {t('inspector.kind')}
        <em>{new Date(ex.created_at).toLocaleDateString(i18n.language)}</em>
        <button type="button" className="s-close" onClick={dismiss} aria-label={t('inspector.close')}>×</button>
      </div>
      <blockquote>{ex.quote}</blockquote>
      <div className="s-kind">
        <span className={`chip i-${ex.intent.toLowerCase()}`}>{t(`intent.${ex.intent}`)}</span>
        <span className="s-maps">{t('editor.becomes', { maps: t(`maps.${ex.intent}`) })}</span>
      </div>
      <textarea value={note} maxLength={2000} rows={2} onChange={(e) => setNote(e.target.value)} placeholder={t('editor.notePlaceholder')} aria-label={t('inspector.note')} />
      {note.trim() !== ex.note && (
        <div className="s-actions">
          <button type="button" className="ghost" onClick={() => setNote(ex.note)}>{t('editor.cancel')}</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void run(() => patch(ex, { note: note.trim() }))}>{t('inspector.saveNote')}</button>
        </div>
      )}

      {links.length > 0 && (
        <div className="s-voice">
          {links.map((l) => {
            const quote = l.quote ?? items.find((e) => e.id === l.excerpt_id)?.quote
            return (
              <div key={l.excerpt_id} className="v-grounded small">
                <span className="v-kind">{t('links.linked')}</span>
                <button type="button" className="link" onClick={() => inspect(l.excerpt_id)}>“{quote ?? t('links.unknown')}”</button>
                <button type="button" className="x" disabled={busy} aria-label={t('links.remove')} title={t('links.remove')} onClick={() => void run(() => patch(ex, { remove_link: l.excerpt_id }))}>×</button>
              </div>
            )
          })}
        </div>
      )}

      <label className="s-file">
        <span>{t('filing.label')}</span>
        <select value={ex.filing.concept_ref ?? ''} disabled={busy} onChange={(e) => void run(() => patch(ex, { filing_ref: e.target.value || null }))}>
          <option value="">{t('filing.unfiledLater')}</option>
          {options.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
      </label>

      <div className="s-actions s-foot">
        {confirmDelete ? (
          <>
            <span>{t('inspector.deleteAsk')}</span>
            <button type="button" className="ghost" onClick={() => setConfirmDelete(false)}>{t('editor.cancel')}</button>
            <button type="button" className="danger" disabled={busy} onClick={() => void run(() => remove(ex))}>{t('inspector.delete')}</button>
          </>
        ) : (
          <>
            <button type="button" className="ghost" onClick={() => setConfirmDelete(true)}>{t('inspector.deleteHighlight')}</button>
            {offScreen && <button type="button" className="primary" onClick={() => { onClose(); openSource(ex) }}>{t('inspector.openSource')}</button>}
          </>
        )}
      </div>
    </div>
  )
}
