import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import {
  runtimeCreateHighlight,
  runtimeSuggestHighlight,
  type Excerpt,
  type ExcerptIntent,
  type HighlightDraft,
  type HighlightSuggestion,
} from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { IconButton } from '../../../components/IconButton'
import { Link } from '../../../components/Link'
import { Textarea } from '../../../components/Textarea'
import { useToast } from '../../../components/Toast'
import { ConceptPicker } from './ConceptPicker'
import { useHighlights } from './HighlightStore'
import { excerptSource, fmtTime, textFragmentUrl, youtubeWatchUrl } from '../video/model'
import { filedAs, saveErrorKey } from './model'

const INTENTS: ExcerptIntent[] = ['INSIGHT', 'DISAGREE', 'QUESTION', 'APPLY']

export interface PendingHighlight { messageId: string; start: number; end: number; quote: string; rect: DOMRect }

/** Where a note's mark is now: its rect, or null once the mark has left the page;
 *  `observe` is the message body whose reflow moves the mark. */
export interface LiveAnchor { rect: () => DOMRect | null; observe?: Element | null }

/**
 * Measure the note, then put it above or below the mark; if neither fits, beside it.
 * Always fully on screen. With a live anchor it follows the mark on window resize,
 * any scroll and a reflow of the message body (once per frame); `onGone` runs when
 * the mark has left the page.
 */
function usePlacement(rect: DOMRect, width: number, anchor?: LiveAnchor, onGone?: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  // Hidden until measured, so it never flashes in the wrong place.
  const [style, setStyle] = useState<CSSProperties>({ left: rect.left, top: rect.bottom, visibility: 'hidden' })
  // Callers build these every render; only a new rect starts over.
  const live = useRef({ anchor, onGone })
  useLayoutEffect(() => { live.current = { anchor, onGone } })
  useLayoutEffect(() => {
    let at = live.current.anchor?.rect() ?? rect
    const fit = () => {
      const h = ref.current?.offsetHeight ?? 300
      // The CSS sets the real width; the argument is only the first guess.
      const vw = window.innerWidth, vh = window.innerHeight, gap = 14
      // The CSS caps the width at the window minus 12 px a side; the clamp keeps left at 12 or more.
      const w = Math.min(ref.current?.offsetWidth || width, vw - 24)
      const cx = Math.min(Math.max(12, at.left + at.width / 2 - w / 2), vw - w - 12)
      const keep = (top: number) => Math.min(Math.max(12, top), vh - h - 12)
      if (at.top - gap - h >= 12) setStyle({ left: cx, top: keep(at.top - gap - h) })
      else if (at.bottom + gap + h <= vh - 12) setStyle({ left: cx, top: keep(at.bottom + gap) })
      else {
        const side = at.left - gap - w >= 12 ? at.left - gap - w : Math.min(at.right + gap, vw - w - 12)
        setStyle({ left: side, top: keep(at.top + at.height / 2 - h / 2) })
      }
    }
    let frame = 0
    const follow = () => {
      if (frame) return
      frame = requestAnimationFrame(() => {
        frame = 0
        const { anchor: a, onGone: gone } = live.current
        const next = a?.rect()
        if (a && !next && gone) return gone()
        if (next) at = next
        fit()
      })
    }
    fit()
    // The note grows when Sai's suggestions arrive; re-fit so it never runs off screen.
    const ro = new ResizeObserver(follow)
    if (ref.current) ro.observe(ref.current)
    const body = live.current.anchor?.observe
    if (body) ro.observe(body)
    const opts = { capture: true, passive: true }
    window.addEventListener('resize', follow)
    document.addEventListener('scroll', follow, opts)
    return () => {
      cancelAnimationFrame(frame)
      ro.disconnect()
      window.removeEventListener('resize', follow)
      document.removeEventListener('scroll', follow, opts)
    }
  }, [rect, width])
  return { ref, style }
}

/**
 * The sticky note that opens on a selection (plan §2.3). The quote, the note
 * and the intent are the person's; the filing and the links are Sai's
 * suggestions, drawn dashed and removable. Without a strong link Sai shows nothing.
 */
export function StickyEditor({ pending, anchor, live, source, refused, onSaved, onCancel }: {
  pending: PendingHighlight
  /** Where the selection is now. The editor never closes on its own: the person's note stays. */
  live?: LiveAnchor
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
  const { ref, style } = usePlacement(pending.rect, 360, live)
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
  const saiFiling = suggestion?.filing
  const saiOption = saiFiling ? { id: saiFiling.concept_ref, label: saiFiling.label, confirmed: concepts.find((c) => c.id === saiFiling.concept_ref)?.confirmed ?? false } : null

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
      const key = saveErrorKey(err)
      toast(key === 'error.refused' && refused ? refused : t(key), 'error')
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
        <IconButton label={t('editor.cancel')} className="s-x" onClick={onCancel}>×</IconButton>
      </div>
      <blockquote>{pending.quote}</blockquote>
      <Textarea ref={noteRef} className="s-field" value={note} maxLength={2000} rows={5} onChange={(e) => setNote(e.target.value)} placeholder={t('editor.notePlaceholder')} aria-label={t('editor.note')} />
      <div className="s-intents" role="radiogroup" aria-label={t('editor.intent')}>
        {INTENTS.map((i) => (
          <Button key={i} role="radio" aria-checked={intent === i} className={`s-intent i-${i.toLowerCase()}`} onClick={() => setIntent(i)}>
            <i aria-hidden />
            {t(`intent.${i}`)}
          </Button>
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
              <p>"{l.quote}"</p>
              {l.note && <span className="v-src">{t('links.youWrote', { note: l.note })}</span>}
              <IconButton label={t('links.remove')} title={t('links.remove')} className="x" onClick={() => setDropped((d) => [...d, l.excerpt_id])}>×</IconButton>
            </div>
          ))}
        </div>
      )}

      <div className="s-file">
        <span>{t('filing.label')}</span>
        <ConceptPicker value={filing} suggestion={saiOption} onChange={setChosen} />
      </div>
      {suggested !== null && filing === suggested && <p className="s-why">{t('filing.saiNote')}</p>}

      <div className="s-actions">
        <Button variant="text" onClick={onCancel}>{t('editor.cancel')}</Button>
        <Button variant="primary" onClick={() => void save()} disabled={saving}>{t(saving ? 'editor.saving' : 'editor.save')}</Button>
      </div>
    </div>
  )
}

/** Read-only note over a saved highlight (hover on its mark or pin). */
export function StickyPeek({ ex, rect, live, onOpen, onEnter, onLeave, onGone }: {
  ex: Excerpt; rect: DOMRect; live?: LiveAnchor; onOpen: () => void; onEnter: () => void; onLeave: () => void; onGone?: () => void
}) {
  const { t, i18n } = useTranslation('saiHighlight')
  const { ref, style } = usePlacement(rect, 320, live, onGone)
  return (
    <div ref={ref} className="sn-hl-sticky is-view" style={style} onMouseEnter={onEnter} onMouseLeave={onLeave} onMouseDown={(e) => e.stopPropagation()}>
      <div className="s-head">
        <span className={`s-dot i-${ex.intent.toLowerCase()}`} aria-hidden />
        {t(`intent.${ex.intent}`)}
        <em>{new Date(ex.created_at).toLocaleDateString(i18n.language)}</em>
      </div>
      {ex.note ? <p className="s-note">{ex.note}</p> : <p className="s-note empty">{t('peek.noNote')}</p>}
      <p className="s-filed">{ex.filing.concept_ref ? t('peek.filed', { label: ex.filing.label || t('filing.unknown') }) : t('filing.unfiled')}</p>
      <div className="s-actions">
        <Button variant="primary" onClick={onOpen}>{t('peek.open')}</Button>
      </div>
    </div>
  )
}

/**
 * A saved highlight, opened from its mark or pin: a sticky note next to the mark,
 * not a side panel. The note, filing, Sai's links and Delete work in place.
 */
export function StickyView({ ex, rect, live, onClose }: { ex: Excerpt; rect: DOMRect; live?: LiveAnchor; onClose: () => void }) {
  const { t } = useTranslation('saiHighlight')
  const { ref, style } = usePlacement(rect, 320, live, onClose)
  // Opened from a mark, so it is usually on screen already; then "Open at source" has nothing to do.
  const offScreen = rect.bottom < 0 || rect.top > window.innerHeight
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
      className="sn-hl-sticky is-view"
      style={style}
      role="dialog"
      aria-label={t('inspector.label')}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        dismiss()
      }}
    >
      <SavedHighlight ex={ex} canOpen={offScreen} onClose={dismiss} />
    </div>
  )
}

/**
 * The parts of a saved highlight. The floating note and the Knowledge side panel
 * draw the same parts, so both read the same; the panel adds the source and,
 * for a web highlight, the words around the quote.
 */
export function SavedHighlight({ ex, panel = false, canOpen, onClose }: { ex: Excerpt; panel?: boolean; canOpen: boolean; onClose: () => void }) {
  const { t, i18n } = useTranslation('saiHighlight')
  const { items, patch, remove, inspect, openSource } = useHighlights()
  const [note, setNote] = useState(ex.note)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const deleted = ex.source_state === 'SOURCE_DELETED'
  const src = excerptSource(ex)
  const web = ex.anchor.kind === 'web' ? ex.anchor : null
  const links = ex.links.filter((l) => l.status !== 'REJECTED')
  const run = async (fn: () => Promise<boolean>) => {
    setBusy(true)
    await fn()
    setBusy(false)
  }
  // A video highlight opens on YouTube at its second; Sai has no video page.
  const external = src?.kind === 'web' ? textFragmentUrl(src.url, src.exact) : src?.kind === 'video' ? youtubeWatchUrl(src.videoId, src.t) : null
  const open = canOpen && !deleted && src && (external
    ? <Link href={external} target="_blank" rel="noopener noreferrer">{t('inspector.openSource')} ↗</Link>
    : <Link onClick={() => { onClose(); openSource(ex) }}>{t('inspector.openSource')}</Link>)

  return (
    <>
      <div className="s-head">
        <span className={`s-dot i-${ex.intent.toLowerCase()}`} aria-hidden />
        {t('inspector.kind')}
        <em>{new Date(ex.created_at).toLocaleDateString(i18n.language)}</em>
        <IconButton label={t('inspector.close')} className="s-x s-close" onClick={onClose}>×</IconButton>
      </div>
      {/* In the panel a web highlight opens as its card: the quote with the words around it on the page. */}
      <blockquote>
        {panel && web?.prefix && <span className="s-ctx">…{web.prefix} </span>}
        {ex.quote}
        {panel && web?.suffix && <span className="s-ctx"> {web.suffix}…</span>}
      </blockquote>
      <div className="s-kind">
        <span className={`chip i-${ex.intent.toLowerCase()}`}>{t(`intent.${ex.intent}`)}</span>
        <span className="s-maps">{t('editor.becomes', { maps: t(`maps.${ex.intent}`) })}</span>
      </div>
      <label className="s-sec">
        <span>{t('inspector.note')}</span>
        <Textarea className="s-field" value={note} maxLength={2000} rows={5} onChange={(e) => setNote(e.target.value)} placeholder={t('editor.notePlaceholder')} />
      </label>
      {note.trim() !== ex.note && (
        <div className="s-actions">
          <Button variant="text" onClick={() => setNote(ex.note)}>{t('editor.cancel')}</Button>
          <Button variant="primary" disabled={busy} onClick={() => void run(() => patch(ex, { note: note.trim() }))}>{t('inspector.saveNote')}</Button>
        </div>
      )}

      {panel && (
        <div className="s-sec">
          <span>{t('inspector.source')}</span>
          <p>
            {deleted ? t('inspector.sourceDeleted')
              : src?.kind === 'video' ? t('inspector.inVideo', { time: fmtTime(src.t) })
                : src?.kind === 'web' ? t('inspector.onSite', { domain: src.domain || src.url })
                  : t(ex.quote_origin === 'SAI_REPLY' ? 'inspector.fromSai' : 'inspector.fromYou')}
          </p>
          {web?.title && <p className="s-title">{web.title}</p>}
        </div>
      )}

      <div className="s-file">
        <span>{t('filing.label')}</span>
        <ConceptPicker value={ex.filing.concept_ref} current={filedAs(ex)} disabled={busy} onChange={(id) => { if (id !== ex.filing.concept_ref) void run(() => patch(ex, { filing_ref: id })) }} />
      </div>

      {links.length > 0 && (
        <div className="s-voice">
          {links.map((l) => {
            const quote = l.quote ?? items.find((e) => e.id === l.excerpt_id)?.quote
            return (
              <div key={l.excerpt_id} className="v-grounded small">
                <span className="v-kind">{t('links.linked')}</span>
                <Link variant="plain" className="v-link" onClick={() => inspect(l.excerpt_id)}>"{quote ?? t('links.unknown')}"</Link>
                <IconButton label={t('links.remove')} title={t('links.remove')} className="x" disabled={busy} onClick={() => void run(() => patch(ex, { remove_link: l.excerpt_id }))}>×</IconButton>
              </div>
            )
          })}
        </div>
      )}

      <div className="s-actions s-foot">
        {confirmDelete ? (
          <>
            <span>{t('inspector.deleteAsk')}</span>
            <Button variant="text" onClick={() => setConfirmDelete(false)}>{t('editor.cancel')}</Button>
            <Button variant="danger" disabled={busy} onClick={() => void run(() => remove(ex))}>{t('inspector.delete')}</Button>
          </>
        ) : (
          <>
            <Button variant="text" onClick={() => setConfirmDelete(true)}>{t('inspector.deleteHighlight')}</Button>
            {open}
          </>
        )}
      </div>
    </>
  )
}
