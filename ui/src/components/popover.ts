import { useEffect, useEffectEvent, useLayoutEffect, useState, type CSSProperties, type RefObject } from 'react'

const GAP = 6
const MARGIN = 8
const ROOM = 200

/**
 * Fixed position for a list under (or over) its trigger, kept inside the viewport.
 * `startFirst`: keep the list at the trigger's left edge while it fits, and end it at the trigger's right edge only
 * when it would leave the window on the right. Otherwise a list in the window's right half ends at the trigger's right edge.
 */
export function placePop(r: { top: number; bottom: number; left: number; right: number; width: number }, vw: number, vh: number, prefer: 'down' | 'up', minWidth = 0, startFirst = false): CSSProperties {
  const below = vh - r.bottom - GAP - MARGIN
  const above = r.top - GAP - MARGIN
  const up = prefer === 'up' ? !(above < ROOM && below > above) : below < ROOM && above > below
  const width = Math.min(vw - 2 * MARGIN, Math.max(r.width, minWidth))
  const atStart = startFirst ? r.left + width <= vw - MARGIN : r.left + r.width / 2 <= vw / 2
  const left = atStart ? r.left : r.right - width
  return {
    position: 'fixed',
    left: Math.max(MARGIN, Math.min(left, vw - MARGIN - width)),
    right: 'auto',
    width,
    maxHeight: Math.max(0, up ? above : below),
    top: up ? 'auto' : r.bottom + GAP,
    bottom: up ? vh - r.top + GAP : 'auto',
  }
}

/**
 * While open: the list's fixed position next to `anchor`, updated on scroll and resize.
 * Pass `list` when the list sizes itself to its rows (width: max-content): its own width then counts, so a list
 * wider than its trigger is placed by the width it really has, and it grows rightward while it fits (`startFirst`).
 */
export function usePopStyle(open: boolean, anchor: RefObject<HTMLElement | null>, prefer: 'down' | 'up', minWidth = 0, list?: RefObject<HTMLElement | null>) {
  const [style, setStyle] = useState<CSSProperties>({ visibility: 'hidden' })
  useLayoutEffect(() => {
    if (!open) return
    let frame = 0
    const place = () => {
      frame = 0
      const el = anchor.current
      if (el) setStyle(placePop(el.getBoundingClientRect(), window.innerWidth, window.innerHeight, prefer, Math.max(minWidth, list?.current?.offsetWidth ?? 0), !!list))
    }
    // One placement per frame: scroll fires many times a frame and each setStyle re-renders the list.
    const update = () => { if (!frame) frame = requestAnimationFrame(place) }
    place()
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    // Rows that arrive or change while open (a live model list) change the list's width.
    const node = list?.current
    const sized = node && typeof ResizeObserver === 'function' ? new ResizeObserver(update) : undefined
    if (node) sized?.observe(node)
    return () => {
      // The next open measures its rows afresh, not under this open's min-width.
      setStyle({ visibility: 'hidden' })
      sized?.disconnect()
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [open, anchor, prefer, minWidth, list])
  return style
}

/**
 * A Ctrl or Meta shortcut (Ctrl+K search, Ctrl+Space hide) closes the list: else the list, on top of
 * everything, would cover the dialog the shortcut opens. The event goes on, so the shortcut still works.
 */
export function closeOnShortcut(target: EventTarget, close: () => void) {
  const onKey = (e: Event) => {
    const k = e as KeyboardEvent
    if (k.ctrlKey || k.metaKey) close()
  }
  // Capture, before a handler can stop the shortcut. An options object: Node's EventTarget (vitest) ignores a bare `true` on remove.
  const opts = { capture: true }
  target.addEventListener('keydown', onKey, opts)
  return () => target.removeEventListener('keydown', onKey, opts)
}

/** While open: a press outside both the trigger's box and the list closes it, and so does a Ctrl/Meta shortcut. */
export function useClickOutside(open: boolean, inside: RefObject<HTMLElement | null>[], close: () => void) {
  const onDown = useEffectEvent((e: MouseEvent) => {
    if (!inside.some((r) => r.current?.contains(e.target as Node))) close()
  })
  const onShortcut = useEffectEvent(() => close())
  useEffect(() => {
    if (!open) return
    // Capture: a React handler that stops the press (a panel, a canvas) must not keep the list open.
    document.addEventListener('mousedown', onDown, true)
    const stopShortcut = closeOnShortcut(window, () => onShortcut())
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      stopShortcut()
    }
  }, [open])
}
