import { useEffect } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { Excerpt } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/Toast'
import { useHighlights } from './HighlightStore'
import { SavedHighlight, StickyView } from './Sticky'
import './highlight.css'

/**
 * One highlight, opened from Knowledge, search or `/?highlight=<id>` (side panel),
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
      toast(t('error.gone'), 'error')
      inspect(null)
    }
  }, [inspecting, loaded, ex, inspect, toast, t])

  useEffect(() => {
    if (!inspecting) return
    // Focus moves into the panel on open and back to what opened it on close.
    const back = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const raf = requestAnimationFrame(() => document.querySelector<HTMLElement>('.sn-hl-insp .s-close')?.focus())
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
  const note = vex && viewing && <StickyView key={vex.id} ex={vex} rect={viewing.rect} live={viewing.live} onClose={() => view(null)} />
  return (
    <>
      {ex && <InspectorBody key={ex.id} ex={ex} />}
      {note && (host ? createPortal(note, host) : note)}
    </>
  )
}

/** The side panel draws the same parts as the floating note (one look, one set of controls). */
function InspectorBody({ ex }: { ex: Excerpt }) {
  const { t } = useTranslation('saiHighlight')
  const { inspect } = useHighlights()
  return (
    <aside className="sn-hl-sticky view sn-hl-insp" aria-label={t('inspector.label')}>
      <SavedHighlight ex={ex} panel canOpen onClose={() => inspect(null)} />
    </aside>
  )
}
