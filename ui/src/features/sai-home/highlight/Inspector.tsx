import { useEffect, useState } from 'react'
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
export function HighlightInspector({ root }: { root?: HTMLElement | null }) {
  const { t } = useTranslation('saiHighlight')
  const toast = useToast()
  const { items, loaded, inspecting, inspect, viewing, view } = useHighlights()
  const ex = inspecting ? items.find((e) => e.id === inspecting) : undefined
  const vex = viewing ? items.find((e) => e.id === viewing.id) : undefined

  useEffect(() => {
    if (inspecting && loaded && !ex) {
      toast(t('error.gone'), 'error')
      inspect(null)
    }
  }, [inspecting, loaded, ex, inspect, toast, t])

  useEffect(() => {
    if (!inspecting) return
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

  useEffect(() => {
    if (viewing && !vex) view(null)
  }, [viewing, vex, view])

  // Portal to the page root: position:fixed inside a transformed ancestor would be trapped.
  const [box] = useState(() => (typeof document === 'undefined' ? null : document.createElement('div')))
  useEffect(() => {
    if (root && box && box.parentNode !== root) root.append(box)
  })
  useEffect(() => () => box?.remove(), [root, box])
  const host = (typeof document === 'undefined' ? null : document.querySelector<HTMLElement>('.sn-root')) ?? (root ? box : null)
  const note = vex && viewing && <StickyView key={vex.id} ex={vex} rect={viewing.rect} live={viewing.live} onClose={() => view(null)} />
  const body = ex && <InspectorBody key={ex.id} ex={ex} />
  return (
    <>
      {body && (host ? createPortal(body, host) : body)}
      {note && (host ? createPortal(note, host) : note)}
    </>
  )
}

function InspectorBody({ ex }: { ex: Excerpt }) {
  const { t } = useTranslation('saiHighlight')
  const { inspect } = useHighlights()
  return (
    <aside className="sn-hl-sticky is-view sn-hl-insp" aria-label={t('inspector.label')}>
      <SavedHighlight ex={ex} panel canOpen onClose={() => inspect(null)} />
    </aside>
  )
}
