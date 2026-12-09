import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { Excerpt } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/useToast'
import { useHighlightActions, useHighlights } from './useHighlights'
import { OpenSourceLink, SavedHighlight, StickyView } from './Sticky'
import { excerptSource, fmtTime } from '../video/model'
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

/** The side panel adds the source and, for a web highlight, the words around the quote. */
function InspectorBody({ ex }: { ex: Excerpt }) {
  const { t } = useTranslation('saiHighlight')
  const { inspect } = useHighlightActions()
  const close = () => inspect(null)
  const src = excerptSource(ex)
  const web = ex.anchor.kind === 'web' ? ex.anchor : null
  const quote = <>
    {web?.prefix && <span className="s-ctx">…{web.prefix} </span>}
    {ex.quote}
    {web?.suffix && <span className="s-ctx"> {web.suffix}…</span>}
  </>
  return (
    <aside className="sn-hl-sticky is-view sn-hl-insp" aria-label={t('inspector.label')}>
      <SavedHighlight ex={ex} quote={quote} open={<OpenSourceLink ex={ex} onClose={close} />} onClose={close}>
        <div className="s-sec">
          <span>{t('inspector.source')}</span>
          <p>
            {ex.source_state === 'SOURCE_DELETED' ? t('inspector.sourceDeleted')
              : src?.kind === 'video' ? t('inspector.inVideo', { time: fmtTime(src.t) })
                : src?.kind === 'web' ? t('inspector.onSite', { domain: src.domain || src.url })
                  : t(ex.quote_origin === 'SAI_REPLY' ? 'inspector.fromSai' : 'inspector.fromYou')}
          </p>
          {web?.title && <p className="s-title">{web.title}</p>}
        </div>
      </SavedHighlight>
    </aside>
  )
}
