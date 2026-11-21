import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import type { StreamMessage } from '../../home/types'
import type { ChatAnchor, Excerpt } from '../../../lib/runtimeApi'
import { Button } from '../../../components/Button'
import { IconButton } from '../../../components/IconButton'
import { followElement, followRange, locateQuote, quoteHash, quoteText, rangeFor, textOffset } from './anchor'
import { MARK, paint, paintMarks, type HlName } from './paint'
import { useHighlights } from './HighlightStore'
import { StickyEditor, StickyPeek, type LiveAnchor, type PendingHighlight } from './Sticky'
import './highlight.css'

/** SPEC excerpt.fields: a quote is the short passage only. */
const QUOTE_MAX = 500

/** Fixed position just above (or below) a rect for a box of width w. */
function placeNear(rect: DOMRect, w: number): CSSProperties {
  const left = Math.min(Math.max(12, rect.left + rect.width / 2 - w / 2), window.innerWidth - w - 12)
  return rect.top > 60 ? { left, top: rect.top - 10, transform: 'translateY(-100%)' } : { left, top: rect.bottom + 10 }
}


/** The rendered body of one message: Sai's Markdown or the person's plain text. */
function bodyIn(wrap: Element | null | undefined): HTMLElement | null {
  return wrap?.querySelector<HTMLElement>(':scope > .sai-msg > .sai-prose, :scope > .sai-msg > .sai-msg__body') ?? null
}
const wrapOf = (root: HTMLElement | null, messageId: string) => root?.querySelector(`[data-message-id="${CSS.escape(messageId)}"]`)

type Selected = PendingHighlight & { range: Range }

const elOf = (n: Node) => (n instanceof Element ? n : n.parentElement)
const rangeAnchor = (get: () => Range | undefined, i = -1) => followRange(get, '.sai-prose, .sai-msg__body', i)
const elementAnchor = (el: Element) => followElement(el, '[data-message-id]')

/** A selection inside one message body that has a server id, or null. */
function readSelection(): Selected | null {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null
  const range = sel.getRangeAt(0)
  const wrap = elOf(range.startContainer)?.closest<HTMLElement>('[data-message-id]')
  const body = bodyIn(wrap)
  if (!wrap || !body || !body.contains(range.startContainer) || !body.contains(range.endContainer)) return null
  // The end-of-answer source list is drawn by the page, not part of what Sai said.
  if (elOf(range.startContainer)?.closest('.sai-cite-summary') || elOf(range.endContainer)?.closest('.sai-cite-summary')) return null
  // Not sel.toString(): that keeps citation chips and joins blocks without the source's line breaks.
  const quote = quoteText(range.cloneContents())
  if (quote.length < 2) return null
  const text = body.textContent ?? ''
  const at = locateQuote(text, quote, textOffset(body, range.startContainer, range.startOffset), textOffset(body, range.endContainer, range.endOffset))
  if (!at) return null
  return { messageId: wrap.dataset.messageId!, start: at.start, end: at.end, quote, rect: range.getBoundingClientRect(), range: range.cloneRange() }
}

/**
 * Highlighting inside the V4 conversation: select → Highlight → sticky note;
 * saved highlights drawn as amber marks with a margin pin; hover shows the
 * note, click opens it as a sticky note at the mark; "Open at source" scrolls here and flashes.
 */
export function useChatHighlights(rootRef: RefObject<HTMLDivElement | null>, threadId: string | null, messages: StreamMessage[], threadTitle?: string) {
  const { t } = useTranslation('saiHighlight')
  const store = useHighlights()
  const { items, focus, clearFocus, view, viewing, landed } = store
  const [pending, setPending] = useState<Selected | null>(null)
  const [editing, setEditing] = useState(false)
  const [peek, setPeek] = useState<{ id: string; rect: DOMRect; live: LiveAnchor } | null>(null)
  const ranges = useRef(new Map<string, Range>())
  const closeTimer = useRef<number | undefined>(undefined)
  const flashTimers = useRef<number[]>([])
  // Its own timer: a highlight flash that starts meanwhile clears flashTimers, not this.
  const outlineTimer = useRef<number | undefined>(undefined)
  const mine = useMemo(() => items.filter((e): e is Excerpt & { anchor: ChatAnchor } => Boolean(threadId) && e.anchor?.kind === 'chat' && e.anchor.thread_id === threadId), [items, threadId])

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
    window.clearTimeout(outlineTimer.current)
    window.clearTimeout(closeTimer.current)
  }, [])
  // Leaving the conversation view closes a note that floats over it.
  useEffect(() => () => view(null), [view])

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
      } else if (wrap) {
        // No mark to flash: the whole message is what was asked for.
        window.clearTimeout(outlineTimer.current)
        rootRef.current?.querySelectorAll('.is-focus').forEach((el) => el.classList.remove('is-focus'))
        wrap.classList.add('is-focus')
        outlineTimer.current = window.setTimeout(() => wrap.classList.remove('is-focus'), 2400)
      }
      clearFocus()
    }, 120)
    return () => window.clearTimeout(id)
  }, [focus, messages, mine, clearFocus, rootRef])

  const hitTest = (x: number, y: number) => {
    for (const [id, r] of ranges.current) {
      const rects = r.getClientRects()
      for (let i = 0; i < rects.length; i++) {
        const rect = rects[i]
        if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) return { id, rect, live: rangeAnchor(() => ranges.current.get(id), i) }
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
  const showPeek = (id: string, rect: DOMRect, live: LiveAnchor) => {
    keepPeek()
    if (peek?.id !== id) setPeek({ id, rect, live })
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
      if (hit && !editing && !viewing) showPeek(hit.id, hit.rect, hit.live)
      else if (peek) dropPeek()
    },
    onClick: (e: React.MouseEvent) => {
      if (fromLayer(e) || !window.getSelection()?.isCollapsed) return
      const hit = hitTest(e.clientX, e.clientY)
      if (hit) {
        setPeek(null)
        view(hit)
      }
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
          <IconButton
            key={ex.id}
            className={`pin i-${ex.intent.toLowerCase()}`}
            label={t('pin.label', { quote: ex.quote.slice(0, 60) })}
            onMouseEnter={(ev) => showPeek(ex.id, ev.currentTarget.getBoundingClientRect(), elementAnchor(ev.currentTarget))}
            onMouseLeave={dropPeek}
            onFocus={(ev) => showPeek(ex.id, ev.currentTarget.getBoundingClientRect(), elementAnchor(ev.currentTarget))}
            onBlur={dropPeek}
            onClick={(ev) => {
              setPeek(null)
              view({ id: ex.id, rect: ev.currentTarget.getBoundingClientRect(), live: elementAnchor(ev.currentTarget) })
            }}
          >
            <span className="pin-mark" aria-hidden />
          </IconButton>
        ))}
      </div>
    )
  }

  const peekEx = peek && !editing && !viewing ? items.find((e) => e.id === peek.id) : undefined
  const tooLong = (pending?.quote.length ?? 0) > QUOTE_MAX
  // Portal to the page root: position:fixed inside a transformed ancestor would be trapped.
  const host = typeof document === 'undefined' ? null : document.querySelector('.sn-root')
  const inner = (
    <>
      {pending && !editing && (
        <Button
          variant="primary"
          className="sn-hl-btn"
          style={placeNear(pending.rect, 132)}
          disabled={tooLong}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setEditing(true)}
        >
          <span className="pen" aria-hidden />
          {tooLong ? t('button.tooLong') : t('button.highlight')}
        </Button>
      )}
      {pending && editing && threadId && (
        <StickyEditor
          pending={pending}
          live={rangeAnchor(() => pending.range)}
          anchor={async (): Promise<ChatAnchor> => ({ kind: 'chat', thread_id: threadId, message_id: pending.messageId, start: pending.start, end: pending.end, quote_hash: await quoteHash(pending.quote) })}
          source={threadTitle}
          onCancel={cancel}
          onSaved={(ex, from) => {
            cancel()
            landed(ex, from)
          }}
        />
      )}
      {peekEx && peek && (
        <StickyPeek key={peekEx.id} ex={peekEx} rect={peek.rect} live={peek.live} onEnter={keepPeek} onLeave={dropPeek} onGone={() => setPeek(null)} onOpen={() => { setPeek(null); view({ id: peekEx.id, rect: peek.live.rect() ?? peek.rect, live: peek.live }) }} />
      )}
    </>
  )
  return { handlers, pins, layer: host ? createPortal(inner, host) : inner }
}
