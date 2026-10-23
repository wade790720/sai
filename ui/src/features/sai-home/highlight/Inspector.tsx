import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { Excerpt } from '../../../lib/runtimeApi'
import { useToast } from '../shell/Toast'
import { excerptSource, fmtTime, textFragmentUrl } from '../video/model'
import { useHighlights } from './HighlightStore'
import { StickyView } from './Sticky'
import './highlight.css'

/**
 * One highlight, opened from Knowledge, search or `/next?highlight=<id>` (side panel),
 * or from its mark or pin on screen (floating sticky note).
 * The quote, intent and note are the person's (solid); the filing is theirs
 * to change; Sai's links are dashed and each can be removed.
 */
export function HighlightInspector() {
  const { t } = useTranslation('saiHighlight')
  const toast = useToast()
  const { items, loaded, inspecting, inspect, viewing, view } = useHighlights()
  const ex = inspecting ? items.find((e) => e.id === inspecting) : undefined
  const vex = viewing ? items.find((e) => e.id === viewing.id) : undefined

  // A link to a highlight that is gone (deleted, or another Workspace) closes with a word, not an empty panel.
  useEffect(() => {
    if (inspecting && loaded && !ex) {
      toast(t('error.gone'))
      inspect(null)
    }
  }, [inspecting, loaded, ex, inspect, toast, t])

  useEffect(() => {
    if (!inspecting) return
    // Focus moves into the panel on open and back to what opened it on close.
    const back = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const raf = requestAnimationFrame(() => document.querySelector<HTMLElement>('.sn-hl-insp .i-close')?.focus())
    const close = (e: KeyboardEvent) => { if (e.key === 'Escape') inspect(null) }
    document.addEventListener('keydown', close)
    return () => {
      cancelAnimationFrame(raf)
      document.removeEventListener('keydown', close)
      if (back?.isConnected) back.focus()
    }
  }, [inspecting, inspect])

  // Deleted here or gone after a 404 re-read (the store already said so): the note closes.
  useEffect(() => {
    if (viewing && !vex) view(null)
  }, [viewing, vex, view])

  // Portal to the page root: position:fixed inside a transformed ancestor would be trapped.
  const host = typeof document === 'undefined' ? null : document.querySelector('.sn-root')
  // Keyed by id only: after a 409 re-read the person's unsaved note draft stays.
  const note = vex && viewing && <StickyView key={vex.id} ex={vex} rect={viewing.rect} onClose={() => view(null)} />
  return (
    <>
      {ex && <InspectorBody key={ex.id} ex={ex} />}
      {note && (host ? createPortal(note, host) : note)}
    </>
  )
}

function InspectorBody({ ex }: { ex: Excerpt }) {
  const { t, i18n } = useTranslation('saiHighlight')
  const { items, concepts, patch, remove, inspect, openSource } = useHighlights()
  const [note, setNote] = useState(ex.note)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const deleted = ex.source_state === 'SOURCE_DELETED'
  const src = excerptSource(ex)
  const web = ex.anchor.kind === 'web' ? ex.anchor : null
  const links = ex.links.filter((l) => l.status !== 'REJECTED')
  const options = ex.filing.concept_ref && !concepts.some((c) => c.id === ex.filing.concept_ref)
    ? [{ id: ex.filing.concept_ref, label: ex.filing.label || t('filing.unknown') }, ...concepts]
    : concepts
  const run = async (fn: () => Promise<boolean>) => {
    setBusy(true)
    await fn()
    setBusy(false)
  }

  return (
    <aside className="sn-hl-insp" aria-label={t('inspector.label')}>
      <div className="i-head">
        <span className="i-kind">{t('inspector.kind')}</span>
        <button type="button" className="i-close" onClick={() => inspect(null)} aria-label={t('inspector.close')}>×</button>
      </div>
      {/* A web highlight opens here as its card: the quote with the words around it on the page. */}
      <blockquote>{web?.prefix && <span className="i-ctx">…{web.prefix} </span>}“{ex.quote}”{web?.suffix && <span className="i-ctx"> {web.suffix}…</span>}</blockquote>
      <span className={`chip i-${ex.intent.toLowerCase()}`}>{t(`intent.${ex.intent}`)}</span>

      <label className="i-sec">
        <span>{t('inspector.note')}</span>
        <textarea value={note} maxLength={2000} rows={3} onChange={(e) => setNote(e.target.value)} placeholder={t('editor.notePlaceholder')} />
      </label>
      {note.trim() !== ex.note && (
        <div className="i-row">
          <button type="button" onClick={() => setNote(ex.note)}>{t('editor.cancel')}</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void run(() => patch(ex, { note: note.trim() }))}>{t('inspector.saveNote')}</button>
        </div>
      )}

      <div className="i-sec">
        <span>{t('inspector.source')}</span>
        {deleted ? t('inspector.sourceDeleted')
          : src?.kind === 'video' ? t('inspector.inVideo', { time: fmtTime(src.t) })
            : src?.kind === 'web' ? t('inspector.onSite', { domain: src.domain || src.url })
              : t(ex.quote_origin === 'SAI_REPLY' ? 'inspector.fromSai' : 'inspector.fromYou')}
        {' · '}
        {new Date(ex.created_at).toLocaleDateString(i18n.language)}
      </div>
      {web?.title && <div className="i-title">{web.title}</div>}
      {!deleted && src?.kind === 'web' && (
        <a className="primary i-open" href={textFragmentUrl(src.url, src.exact)} target="_blank" rel="noopener noreferrer">{t('inspector.openSource')} ↗</a>
      )}
      {!deleted && src && src.kind !== 'web' && (
        <button
          type="button"
          className="primary i-open"
          onClick={() => {
            inspect(null)
            openSource(ex)
          }}
        >
          {t('inspector.openSource')}
        </button>
      )}

      <label className="i-sec">
        <span>{t('filing.label')}</span>
        <select value={ex.filing.concept_ref ?? ''} disabled={busy} onChange={(e) => void run(() => patch(ex, { filing_ref: e.target.value || null }))}>
          <option value="">{t('filing.unfiled')}</option>
          {options.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
      </label>

      {links.length > 0 && (
        <div className="i-links">
          {links.map((l) => {
            const quote = l.quote ?? items.find((e) => e.id === l.excerpt_id)?.quote
            return (
              <div key={l.excerpt_id} className="sn-hl-sai">
                <span className="v-kind">{t('links.kind')}</span>
                <button type="button" className="link" onClick={() => inspect(l.excerpt_id)}>“{quote ?? t('links.unknown')}”</button>
                <button type="button" className="x" disabled={busy} aria-label={t('links.remove')} title={t('links.remove')} onClick={() => void run(() => patch(ex, { remove_link: l.excerpt_id }))}>×</button>
              </div>
            )
          })}
        </div>
      )}

      <div className="i-danger">
        {confirmDelete ? (
          <>
            <span>{t('inspector.deleteAsk')}</span>
            <button type="button" onClick={() => setConfirmDelete(false)}>{t('editor.cancel')}</button>
            <button type="button" className="danger" disabled={busy} onClick={() => void run(() => remove(ex))}>{t('inspector.delete')}</button>
          </>
        ) : (
          <button type="button" className="ghost" onClick={() => setConfirmDelete(true)}>{t('inspector.deleteHighlight')}</button>
        )}
      </div>
    </aside>
  )
}
