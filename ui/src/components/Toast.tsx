/*
 * The closable form takes its interaction design from React Bits "SwipeToast" (https://reactbits.dev/micro/swipe-toast).
 * Copyright (c) 2026 David Haz. MIT + Commons Clause License Condition v1.0, full text in REACT-BITS-LICENSE.md.
 * Rewritten for Sai: no code or package from it; CSS transitions on transform and opacity, Sai tokens, a close
 * button that is always there, an alert role for errors, both reduced-motion switches.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { cx, layerRoot, prefersStill } from './cx'

export type ToastTone = 'info' | 'error'
export type ToastCloseReason = 'timeout' | 'swipe' | 'close' | 'escape'

/** How long a notice stays when nobody points at it or focuses it. */
export const TOAST_MS = 3200
/** How long the leaving fade takes; the CSS transition uses the same time. */
export const TOAST_EXIT_MS = 200
/** A pull toward the window edge this far, in pixels, closes the notice. */
const SWIPE_PX = 40
/**
 * The window edge the notice stack sits on, for the whole app. Top centre: measured against dialogs, the drawer,
 * both composers, menus and lists, it covers no action button there (bottom centre covered the chat draft, a menu
 * row and a tall dialog's action row; bottom right covered 送出). The CSS, the swipe and the entry follow it.
 */
export const TOAST_EDGE: 'top' | 'bottom' = 'top'
/** +1 when the notice leaves downward, -1 upward: a swipe and the leaving move go toward the edge. */
const OUT = TOAST_EDGE === 'top' ? -1 : 1

interface ToastProps {
  tone?: ToastTone
  className?: string
  children: ReactNode
  /** With `onClose` the notice can be closed: the close button, a swipe down, or the timer. Without it the notice is plain content. */
  onClose?: (reason: ToastCloseReason) => void
  /** Name of the close button. Required with `onClose`. */
  closeLabel?: string
  /** Milliseconds until the notice closes itself; 0 keeps it open. The timer waits while the pointer or the keyboard focus is on it. */
  duration?: number
  /** Closes the notice from outside (the provider's Esc). Changing it to a reason starts the leaving fade. */
  closing?: ToastCloseReason
  /** False when the caller announces the text itself; the card then has no live role, so it is read once. */
  live?: boolean
}

const ROLE = (tone: ToastTone) => (tone === 'error' ? 'alert' : 'status')

/** A short notice. An error is announced at once (role="alert"); the rest wait their turn (role="status"). */
export function Toast(props: ToastProps) {
  if (props.onClose) return <ClosableToast {...props} onClose={props.onClose} />
  const { tone = 'info', className, children } = props
  return (
    <div role={ROLE(tone)} className={cx('d-alert d-alert-soft sai-toast', tone === 'error' && 'd-alert-error', className)}>
      {children}
    </div>
  )
}

function ClosableToast({ tone = 'info', className, children, onClose, closeLabel, duration = 0, closing, live = true }: ToastProps & { onClose: (reason: ToastCloseReason) => void }) {
  const [leaving, setLeaving] = useState(false)
  const card = useRef<HTMLDivElement>(null)
  const hold = useRef({ hover: false, focus: false, drag: false })
  const timer = useRef<number | undefined>(undefined)
  const left = useRef(duration)
  const started = useRef(0)
  const closed = useRef(false)
  const drag = useRef<{ id: number; startY: number; dy: number } | null>(null)
  const latest = useRef(onClose)
  latest.current = onClose

  /** Runs the timer only while nothing holds the notice: pointer, focus, a drag, or a hidden tab. */
  const sync = () => {
    const h = hold.current
    const paused = closed.current || h.hover || h.focus || h.drag || document.hidden
    if (paused && timer.current !== undefined) {
      window.clearTimeout(timer.current)
      timer.current = undefined
      left.current -= performance.now() - started.current
    } else if (!paused && timer.current === undefined && duration > 0) {
      started.current = performance.now()
      timer.current = window.setTimeout(() => close('timeout'), Math.max(0, left.current))
    }
  }

  /** `fall` > 0 is a swipe: the notice keeps moving toward the edge by that many pixels while it fades. */
  const close = (reason: ToastCloseReason, fall = 0) => {
    if (closed.current) return
    closed.current = true
    sync()
    const el = card.current
    if (el && fall) el.style.transform = `translateY(${OUT * fall}px)`
    setLeaving(true)
    // Esc is answered at once: the person asked for it and has nothing to watch.
    if (reason === 'escape' || prefersStill(el)) latest.current(reason)
    else window.setTimeout(() => latest.current(reason), TOAST_EXIT_MS)
  }
  const closeRef = useRef(close)
  closeRef.current = close

  useEffect(() => {
    const onVisibility = () => sync()
    sync()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      window.clearTimeout(timer.current)
      // StrictMode mounts the effect again; the next sync() must see no timer and start one.
      timer.current = undefined
    }
    // The timer is set up once; sync reads refs only.
  }, [])

  useEffect(() => { if (closing) closeRef.current(closing) }, [closing])

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || closed.current || (e.target as HTMLElement).closest('button')) return
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* a synthetic pointer has nothing to capture */ }
    drag.current = { id: e.pointerId, startY: e.clientY, dy: 0 }
    e.currentTarget.dataset.dragging = ''
    hold.current.drag = true
    sync()
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    // ponytail: only moves toward the edge count; a pull the other way just stays put (no rubber band).
    d.dy = Math.max(0, OUT * (e.clientY - d.startY))
    e.currentTarget.style.transform = d.dy ? `translateY(${OUT * d.dy}px)` : ''
  }
  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    drag.current = null
    hold.current.drag = false
    delete e.currentTarget.dataset.dragging
    if (d.dy >= SWIPE_PX) return close('swipe', d.dy + e.currentTarget.offsetHeight)
    e.currentTarget.style.transform = ''
    sync()
  }

  return (
    <div
      ref={card}
      role={live ? ROLE(tone) : undefined}
      className={cx('d-alert d-alert-soft sai-toast sai-toast--closable', tone === 'error' && 'd-alert-error', className)}
      data-leaving={leaving || undefined}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onPointerEnter={(e) => { if (e.pointerType === 'mouse') { hold.current.hover = true; sync() } }}
      onPointerLeave={(e) => { if (e.pointerType === 'mouse') { hold.current.hover = false; sync() } }}
      onFocus={() => { hold.current.focus = true; sync() }}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) { hold.current.focus = false; sync() } }}
    >
      <span className="sai-toast__body">{children}</span>
      <button type="button" className="sai-toast__close" aria-label={closeLabel} onClick={() => close('close')}>
        <X size={14} aria-hidden="true" />
      </button>
    </div>
  )
}

/** Shows a short notice. `tone: 'error'` makes it an alert. */
export type ShowToast = (message: string, tone?: ToastTone) => void

const ToastContext = createContext<ShowToast>(() => undefined)

interface Shown { id: number; message: string; tone: ToastTone; from: Element | null; closing?: ToastCloseReason }

/** At most this many notices at once; a new one pushes out the oldest. */
const STACK = 3

/**
 * Focus goes back to the control that showed the notice. When that control is gone, hidden or disabled, it goes to
 * the page's main area, never to the top of the page.
 */
function refocus(from: Element | null) {
  const back = from instanceof HTMLElement && from.isConnected && !from.matches(':disabled') && from.getClientRects().length ? from : null
  if (back) { back.focus(); return }
  const main = layerRoot().querySelector<HTMLElement>('main') ?? document.querySelector<HTMLElement>('main')
  if (!main) return
  if (!main.hasAttribute('tabindex')) main.tabIndex = -1
  main.focus()
}

/**
 * Other layers that close on Esc. The engine keeps its help and index markup in the page and opens them with `.on`;
 * `#map.csel` and the link card's close button mean it has a star-map selection that Esc clears.
 */
const ESC_LAYERS = '[role="dialog"], [role="alertdialog"], [aria-modal="true"], [role="menu"], [role="listbox"]'
const ENGINE_LAYERS = '#help.on, #pal.on, #hint.on, #v84index.on, #map.csel, #mapside [data-kclose]'
/** Focused places whose own Esc comes first: text fields (inline rename) and the workspace panel. A switch or a checkbox is an input with no Esc of its own. */
const ESC_FOCUS = 'input:not([type="checkbox"]):not([type="radio"]):not([type="button"]):not([type="submit"]):not([type="range"]), textarea, select, [contenteditable]:not([contenteditable="false"]), .v84r-panelwrap'
// A hint counts only while focus is on its control: that is the only time the hint's own Esc runs.
const hintFocused = (a: Element) =>
  [...document.querySelectorAll('[role="tooltip"]')].some((t) => a.closest('.sai-tooltip-anchor')?.querySelector(`[aria-describedby~="${t.id}"]`))
const otherLayerOpen = () => {
  const a = document.activeElement
  if (a && (a.closest(ESC_FOCUS) || hintFocused(a))) return true
  return Boolean(document.querySelector(ENGINE_LAYERS)) ||
    [...document.querySelectorAll(ESC_LAYERS)].some((el) => !el.closest('#help, #v84index, .sai-toast-stack'))
}

/**
 * The one place notices appear: a stack at the TOAST_EDGE of the window, centred. Short-lived notices only; a lasting
 * failure stays on the message or the page. Esc closes the newest notice when focus is in the stack or no other
 * layer that closes on Esc is open; otherwise that layer gets the Esc and the notice times out by itself.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation('common')
  const [shown, setShown] = useState<Shown[]>([])
  // The list as of the last change, so two notices shown in one tick both see what is on screen.
  const list = useRef<Shown[]>([])
  const commit = (next: Shown[]) => { list.current = next; setShown(next) }
  const counter = useRef(0)
  const stack = useRef<HTMLDivElement>(null)
  const holds = (id: number) => Boolean(stack.current?.querySelector(`[data-toast="${id}"]`)?.contains(document.activeElement))

  const show = useCallback<ShowToast>((message, tone = 'info') => {
    const all = list.current
    // A pushed-out notice that holds focus hands it back first, so the new notice remembers the right control.
    const out = all.slice(0, Math.max(0, all.length + 1 - STACK))
    const holder = out.find((s) => holds(s.id))
    if (holder) refocus(holder.from)
    const active = document.activeElement
    const from = active && active !== document.body ? active : null
    counter.current += 1
    commit([...all, { id: counter.current, message, tone, from }].slice(-STACK))
  }, [])

  /** A timeout never moves focus unless focus was in the notice; a user close also brings back focus that was lost. */
  const remove = (item: Shown, reason: ToastCloseReason) => {
    const active = document.activeElement
    const lost = holds(item.id) || (reason !== 'timeout' && (!active || active === document.body))
    commit(list.current.filter((s) => s.id !== item.id))
    if (lost) refocus(item.from)
  }

  const newest = [...shown].reverse().find((s) => !s.closing)
  useEffect(() => {
    if (!newest) return undefined
    // Capture, so focus inside the stack is answered before a dialog around the page.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.isComposing || e.defaultPrevented) return
      if (!stack.current?.contains(document.activeElement) && otherLayerOpen()) return
      e.preventDefault()
      e.stopPropagation()
      commit(list.current.map((s) => (s.id === newest.id ? { ...s, closing: 'escape' } : s)))
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [newest])

  const said = (tone: ToastTone) => shown.filter((s) => s.tone === tone && !s.closing).map((s) => <p key={s.id}>{s.message}</p>)
  return (
    <ToastContext.Provider value={show}>
      {children}
      {/* Always in the page and empty at first, so each notice's text is an addition that screen readers read once. */}
      <div role="status" aria-live="polite" className="sai-toast-live">{said('info')}</div>
      <div role="alert" aria-live="assertive" className="sai-toast-live">{said('error')}</div>
      {shown.length > 0 && createPortal(
        <div ref={stack} className="sai-toast-stack" data-edge={TOAST_EDGE}>
          {shown.map((s) => (
            <div key={s.id} data-toast={s.id}>
              <Toast tone={s.tone} live={false} duration={TOAST_MS} closeLabel={t('actions.closeNotice')} closing={s.closing} onClose={(reason) => remove(s, reason)}>
                {s.message}
              </Toast>
            </div>
          ))}
        </div>,
        layerRoot(),
      )}
    </ToastContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export const useToast = () => useContext(ToastContext)
