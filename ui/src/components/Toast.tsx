/*
 * The dismissible form is adapted from React Bits "SwipeToast" (https://reactbits.dev/micro/swipe-toast, registry
 * SwipeToast-TS-CSS). Copyright (c) 2026 David Haz. MIT + Commons Clause License Condition v1.0, full text in
 * REACT-BITS-LICENSE.md.
 * Changed for Sai: one Toast with two forms, Sai tokens, framer-motion (already in Sai) instead of `motion`, a lucide
 * icon, a close button that is always there, an alert role for errors, a visible focus ring, text from the caller,
 * both reduced-motion switches. The caller places the toast; the fixed position and the height collapse are gone.
 */
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { animate, motion, useMotionValue } from 'framer-motion'
import { X } from 'lucide-react'
import { cx, prefersStill } from './cx'

export type ToastCloseReason = 'timeout' | 'swipe' | 'close' | 'escape'

interface ToastProps {
  tone?: 'info' | 'error'
  className?: string
  children: ReactNode
  /** With `onClose` the toast can be closed: the close button, Esc, a swipe down, or the timer. Without it the toast is a plain notice. */
  onClose?: (reason: ToastCloseReason) => void
  /** Name of the close button. Required with `onClose`. */
  closeLabel?: string
  /** Milliseconds until the toast closes itself; a thin line shows the time left. 0 keeps it open. The timer waits while the pointer or the keyboard focus is on the toast. */
  duration?: number
}

/** A short notice. An error is announced at once (role="alert"); the rest wait their turn (role="status"). */
export function Toast(props: ToastProps) {
  if (props.onClose) return <DismissibleToast {...props} onClose={props.onClose} />
  const { tone = 'info', className, children } = props
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={cx('d-alert d-alert-soft sai-toast', tone === 'error' && 'd-alert-error', className)}>
      {children}
    </div>
  )
}

const SWIPE_PX = 40
const FLICK = 0.11
const DEAD_ZONE = 3
const EXIT_MS = 200
const EASE_OUT = [0.23, 1, 0.32, 1] as const
const BURN = [{ transform: 'scaleX(1)' }, { transform: 'scaleX(0)' }]

/** Pulling up meets resistance: the toast only leaves downwards. */
const rubberband = (over: number, dim = 24, c = 0.55) => (over * dim * c) / (dim + c * Math.abs(over))

function DismissibleToast({ tone = 'info', className, children, onClose, closeLabel, duration = 0 }: ToastProps & { onClose: (reason: ToastCloseReason) => void }) {
  const [leaving, setLeaving] = useState(false)
  const card = useRef<HTMLDivElement>(null)
  const fuse = useRef<HTMLElement>(null)
  const burn = useRef<Animation | null>(null)
  const drag = useRef<{ id: number; startY: number; grab: number | null; hist: [number, number][] } | null>(null)
  const hold = useRef({ hover: false, focus: false, drag: false, hidden: false })
  const closed = useRef(false)
  const latest = useRef(onClose)
  latest.current = onClose
  const y = useMotionValue(0)
  const fade = useMotionValue(1)

  const syncTimer = () => {
    const a = burn.current
    if (!a) return
    const h = hold.current
    if (h.hover || h.focus || h.drag || h.hidden) a.pause()
    else if (a.playState === 'paused') a.play()
  }

  /** `fall` > 0 is a swipe: the toast keeps moving down by that many pixels while it fades. */
  const close = (reason: ToastCloseReason, fall = 0, velocity = 0) => {
    if (closed.current) return
    closed.current = true
    burn.current?.pause()
    setLeaving(true)
    const still = prefersStill(card.current)
    // Esc is answered at once: a keyboard user asked for it and has nothing to watch.
    const now = still || reason === 'escape'
    if (fall && !still) animate(y, fall, { type: 'spring', duration: 0.3, bounce: 0, velocity })
    animate(fade, 0, { duration: now ? 0 : EXIT_MS / 1000, ease: EASE_OUT }).then(() => latest.current(reason))
  }
  const closeRef = useRef(close)
  closeRef.current = close

  useEffect(() => {
    if (duration <= 0 || !fuse.current?.animate) return undefined
    const a = fuse.current.animate(BURN, { duration, easing: 'linear', fill: 'forwards' })
    a.onfinish = () => closeRef.current('timeout')
    burn.current = a
    syncTimer()
    const onVisibility = () => { hold.current.hidden = document.hidden; syncTimer() }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      a.onfinish = null
      a.cancel()
      burn.current = null
    }
  }, [duration])

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || drag.current || closed.current || (e.target as HTMLElement).closest('button')) return
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* a synthetic pointer has nothing to capture */ }
    y.stop()
    drag.current = { id: e.pointerId, startY: e.clientY, grab: null, hist: [[performance.now(), y.get()]] }
    hold.current.drag = true
    syncTimer()
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    if (d.grab === null) {
      if (Math.abs(e.clientY - d.startY) < DEAD_ZONE) return
      d.grab = e.clientY - y.get()
    }
    const raw = e.clientY - d.grab
    const next = raw >= 0 ? raw : rubberband(raw)
    y.set(next)
    d.hist.push([performance.now(), next])
    if (d.hist.length > 4) d.hist.shift()
  }
  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== e.pointerId) return
    drag.current = null
    hold.current.drag = false
    const dy = y.get()
    const [t0, y0] = d.hist[0]
    const [t1, y1] = d.hist[d.hist.length - 1]
    const v = d.hist.length < 2 || performance.now() - t1 > 100 ? 0 : (y1 - y0) / Math.max(1, t1 - t0)
    if (dy > 0 && (v > FLICK || (dy >= SWIPE_PX && v >= 0))) return close('swipe', dy + e.currentTarget.offsetHeight, v * 1000)
    if (d.grab !== null) animate(y, 0, prefersStill(card.current) ? { duration: 0 } : { type: 'spring', duration: 0.5, bounce: 0.2, velocity: v * 1000 })
    syncTimer()
  }

  return (
    <div className="sai-toast-lift">
      <motion.div
        ref={card}
        role={tone === 'error' ? 'alert' : 'status'}
        className={cx('d-alert d-alert-soft sai-toast sai-toast--closable', tone === 'error' && 'd-alert-error', className)}
        data-leaving={leaving || undefined}
        style={{ y, opacity: fade }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onPointerEnter={(e) => { if (e.pointerType === 'mouse') { hold.current.hover = true; syncTimer() } }}
        onPointerLeave={(e) => { if (e.pointerType === 'mouse') { hold.current.hover = false; syncTimer() } }}
        onFocus={() => { hold.current.focus = true; syncTimer() }}
        onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) { hold.current.focus = false; syncTimer() } }}
        onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); close('escape') } }}
      >
        <span className="sai-toast__body">{children}</span>
        <button type="button" className="sai-toast__close" aria-label={closeLabel} onClick={() => close('close')}>
          <X size={14} aria-hidden="true" />
        </button>
        {duration > 0 && <i ref={fuse} className="sai-toast__fuse" aria-hidden="true" />}
      </motion.div>
    </div>
  )
}
