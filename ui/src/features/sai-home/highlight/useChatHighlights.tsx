import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { StreamMessage } from '../../home/types'
import type { ExcerptIntent } from '../../../lib/runtimeApi'
import { locateQuote, rangeFor, textOffset } from './anchor'
import { useHighlights } from './HighlightStore'
import { StickyEditor, StickyPeek, type PendingHighlight } from './Sticky'
import './highlight.css'

/** SPEC excerpt.fields: a quote is the short passage only. */
const QUOTE_MAX = 500

/** Fixed position just above (or below) a rect for a box of width w. */
function placeNear(rect: DOMRect, w: number): CSSProperties {
  const left = Math.min(Math.max(12, rect.left + rect.width / 2 - w / 2), window.innerWidth - w - 12)
  return rect.top > 60 ? { left, top: rect.top - 10, transform: 'translateY(-100%)' } : { left, top: rect.bottom + 10 }
}

// Marks are painted with the CSS Custom Highlight API: no DOM is inserted into
// rendered Markdown, so React's own tree is never touched. One registry per
// intent, because a ::highlight() rule cannot read a per-range colour.
// Insight keeps the plain `sai-hl` name: it is the base amber.
const MARK = { INSIGHT: 'sai-hl', DISAGREE: 'sai-hl-disagree', QUESTION: 'sai-hl-question', APPLY: 'sai-hl-apply' } as const satisfies Record<ExcerptIntent, string>
type HlName = (typeof MARK)[ExcerptIntent] | 'sai-hl-pending' | 'sai-hl-flash'
function paint(name: HlName, ranges: Range[]) {
  if (typeof CSS === 'undefined' || !('highlights' in CSS)) return
  if (!ranges.length) return void CSS.highlights.delete(name)
  const h = new Highlight(...ranges)
  // The new selection and the "open at source" flash draw over the saved marks.
  if (name === 'sai-hl-pending' || name === 'sai-hl-flash') h.priority = 1
  CSS.highlights.set(name, h)
}
const paintMarks = (byName: Map<HlName, Range[]>) => Object.values(MARK).forEach((n) => paint(n, byName.get(n) ?? []))

/** The rendered body of one message: Sai's Markdown or the person's plain text. */
function bodyIn(wrap: Element | null | undefined): HTMLElement | null {
  return wrap?.querySelector<HTMLElement>(':scope > .sai-msg > .sai-prose, :scope > .sai-msg > .sai-msg__body') ?? null
}
const wrapOf = (root: HTMLElement | null, messageId: string) => root?.querySelector(`[data-message-id="${CSS.escape(messageId)}"]`)

type Selected = PendingHighlight & { range: Range }

/** A selection inside one message body that has a server id, or null. */
function readSelection(): Selected | null {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null
  const range = sel.getRangeAt(0)
  const elOf = (n: Node) => (n instanceof Element ? n : n.parentElement)
  const wrap = elOf(range.startContainer)?.closest<HTMLElement>('[data-message-id]')
  const body = bodyIn(wrap)
  if (!wrap || !body || !body.contains(range.startContainer) || !body.contains(range.endContainer)) return null
  // The end-of-answer source list is drawn by the page, not part of what Sai said.
  if (elOf(range.startContainer)?.closest('.sai-cite-summary') || elOf(range.endContainer)?.closest('.sai-cite-summary')) return null
  const quote = sel.toString().trim()
  if (quote.length < 2) return null
  const text = body.textContent ?? ''
  const at = locateQuote(text, quote, textOffset(body, range.startContainer, range.startOffset), textOffset(body, range.endContainer, range.endOffset))
  if (!at) return null
  return { messageId: wrap.dataset.messageId!, start: at.start, end: at.end, quote, rect: range.getBoundingClientRect(), range: range.cloneRange() }
}

/**
 * Highlighting inside the V4 conversation: select → Highlight → sticky note;
 * saved highlights drawn as amber marks with a margin pin; hover shows the
 * note, click opens the inspector; "Open at source" scrolls here and flashes.
 */
export function useChatHighlights(rootRef: RefObject<HTMLDivElement | null>, threadId: string | null, messages: StreamMessage[], threadTitle?: string) {
  const { t } = useTranslation('saiHighlight')
  const store = useHighlights()
  const { items, focus, clearFocus, inspect, landed } = store
  const [pending, setPending] = useState<Selected | null>(null)
  const [editing, setEditing] = useState(false)
  const [peek, setPeek] = useState<{ id: string; rect: DOMRect } | null>(null)
  const ranges = useRef(new Map<string, Range>())
  const closeTimer = useRef<number | undefined>(undefined)
  const flashTimers = useRef<number[]>([])
  const mine = useMemo(() => items.filter((e) => threadId && e.anchor?.thread_id === threadId), [items, threadId])

  // Offsets first, then the first occurrence; a quote that is gone draws nothing.
  useLayoutEffect(() => {
    const map = new Map<string, Range>()
    const byName = new Map<HlName, Range[]>()
    for (const ex of mine) {
      const body = bodyIn(wrapOf(rootRef.current, ex.anchor.message_id))
      if (!body) continue
      const at = locateQuote(body.textContent ?? '', ex.quote, ex.anchor.start, ex.anchor.end)
      const r = at && rangeFor(body, at.start, at.end)
      if (!r) continue
      map.set(ex.id, r)
      const name = MARK[ex.intent] ?? MARK.INSIGHT
      byName.set(name, [...(byName.get(name) ?? []), r])
    }
    ranges.current = map
    paintMarks(byName)
  }, [mine, messages, rootRef])

  useEffect(() => paint('sai-hl-pending', editing && pending ? [pending.range] : []), [editing, pending])

  useEffect(() => () => {
    paintMarks(new Map())
    paint('sai-hl-pending', [])
    paint('sai-hl-flash', [])
    flashTimers.current.forEach((id) => window.clearTimeout(id))
    window.clearTimeout(closeTimer.current)
  }, [])

  // Another conversation: nothing selected or open from the previous one survives.
  const [shownThread, setShownThread] = useState(threadId)
  if (shownThread !== threadId) {
    setShownThread(threadId)
    setPending(null)
    setEditing(false)
    setPeek(null)
  }

  // Open at source. Waits until the message is on screen, and runs after
  // openThread's own scroll-to-bottom frame.
  useEffect(() => {
    if (!focus || !wrapOf(rootRef.current, focus.messageId)) return
    const id = window.setTimeout(() => {
      const wrap = wrapOf(rootRef.current, focus.messageId)
      const r = focus.excerptId ? ranges.current.get(focus.excerptId) : undefined
      const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      ;(r?.startContainer.parentElement ?? wrap)?.scrollIntoView({ block: 'center', behavior: still ? 'auto' : 'smooth' })
      if (r) {
        flashTimers.current.forEach((x) => window.clearTimeout(x))
        flashTimers.current = [0, 1, 2, 3, 4].map((k) => window.setTimeout(() => paint('sai-hl-flash', k % 2 === 0 && k < 4 ? [r] : []), 350 + k * 380))
      }
      clearFocus()
    }, 120)
    return () => window.clearTimeout(id)
  }, [focus, messages, mine, clearFocus, rootRef])

  const hitTest = (x: number, y: number) => {
    for (const [id, r] of ranges.current) {
      for (const rect of r.getClientRects()) {
        if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) return { id, rect }
      }
    }
    return null
  }
  const keepPeek = () => window.clearTimeout(closeTimer.current)
  const dropPeek = () => {
    window.clearTimeout(closeTimer.current)
    // Long enough to move the pointer from the mark onto the note.
    closeTimer.current = window.setTimeout(() => setPeek(null), 260)
  }
  const showPeek = (id: string, rect: DOMRect) => {
    keepPeek()
    if (peek?.id !== id) setPeek({ id, rect })
  }
  const fromLayer = (e: React.SyntheticEvent) => Boolean((e.target as Element).closest?.('.sn-hl-btn, .sn-hl-sticky, .sn-hl-pins'))

  const handlers = {
    onMouseUp: (e: React.MouseEvent) => {
      // The layer is portaled, but React still bubbles its events here. Clicking
      // "Highlight" must not re-read the selection: the note's textarea clears it.
      if (editing || fromLayer(e)) return
      window.setTimeout(() => setPending(readSelection()), 0)
    },
    // Shift+arrow selections (keyboard users) show the same Highlight button.
    onKeyUp: (e: React.KeyboardEvent) => {
      if (editing || fromLayer(e) || !e.shiftKey) return
      window.setTimeout(() => setPending(readSelection()), 0)
    },
    onMouseMove: (e: React.MouseEvent) => {
      if (fromLayer(e)) return
      const hit = hitTest(e.clientX, e.clientY)
      rootRef.current?.classList.toggle('is-over-mark', Boolean(hit))
      if (hit && !editing) showPeek(hit.id, hit.rect)
      else if (peek) dropPeek()
    },
    onClick: (e: React.MouseEvent) => {
      if (fromLayer(e) || !window.getSelection()?.isCollapsed) return
      const hit = hitTest(e.clientX, e.clientY)
      if (hit) inspect(hit.id)
    },
    onScroll: () => {
      if (pending && !editing) setPending(null)
      if (peek) setPeek(null)
    },
  }

  const cancel = () => {
    setPending(null)
    setEditing(false)
    window.getSelection()?.removeAllRanges()
  }

  /** One pin per highlight of this message, in the margin. */
  const pins = (messageId: string) => {
    const list = mine.filter((e) => e.anchor.message_id === messageId)
    if (!list.length) return null
    return (
      <div className="sn-hl-pins">
        {list.map((ex) => (
          <button
            key={ex.id}
            type="button"
            className={`pin i-${ex.intent.toLowerCase()}`}
            aria-label={t('pin.label', { quote: ex.quote.slice(0, 60) })}
            onMouseEnter={(ev) => showPeek(ex.id, ev.currentTarget.getBoundingClientRect())}
            onMouseLeave={dropPeek}
            onFocus={(ev) => showPeek(ex.id, ev.currentTarget.getBoundingClientRect())}
            onBlur={dropPeek}
            onClick={() => inspect(ex.id)}
          />
        ))}
      </div>
    )
  }

  const peekEx = peek && !editing ? items.find((e) => e.id === peek.id) : undefined
  const tooLong = (pending?.quote.length ?? 0) > QUOTE_MAX
  // Portal to the page root: position:fixed inside a transformed ancestor would be trapped.
  const host = typeof document === 'undefined' ? null : document.querySelector('.sn-root')
  const inner = (
    <>
      {pending && !editing && (
        <button
          type="button"
          className="sn-hl-btn"
          style={placeNear(pending.rect, 132)}
          disabled={tooLong}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setEditing(true)}
        >
          <span className="pen" aria-hidden />
          {tooLong ? t('button.tooLong') : t('button.highlight')}
        </button>
      )}
      {pending && editing && threadId && (
        <StickyEditor
          pending={pending}
          threadId={threadId}
          source={threadTitle}
          onCancel={cancel}
          onSaved={(ex, from) => {
            cancel()
            landed(ex, from)
          }}
        />
      )}
      {peekEx && peek && (
        <StickyPeek key={peekEx.id} ex={peekEx} rect={peek.rect} onEnter={keepPeek} onLeave={dropPeek} onOpen={() => { setPeek(null); inspect(peekEx.id) }} />
      )}
    </>
  )
  return { handlers, pins, layer: host ? createPortal(inner, host) : inner }
}
