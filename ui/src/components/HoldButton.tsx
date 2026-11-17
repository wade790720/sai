/*
 * Adapted from React Bits "HoldButton" (https://reactbits.dev/micro/hold-button, registry HoldButton-TS-CSS).
 * Copyright (c) 2026 David Haz. MIT + Commons Clause License Condition v1.0, full text in REACT-BITS-LICENSE.md.
 * Changed for Sai: Sai tokens and the shared button size, the fill moves with transform only (no wave, glow or blur),
 * a second way to confirm that needs no holding (keyboard, assistive technology, a short tap), a spoken state,
 * a progress value, text from the caller, both reduced-motion switches.
 */
import { useEffect, useId, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { cx } from './cx'

type Phase = 'idle' | 'holding' | 'confirm' | 'done'

const TAP_MS = 250
const HIT_PAD = 10
/** A second press this soon after the first is a double click, not a confirmation. */
const ARM_MS = 400
const CONFIRM_MS = 5000

/**
 * A destructive action that needs a deliberate confirmation. Two ways, both with a confirm step:
 * - press and hold with the pointer for `holdTime`; letting go early cancels;
 * - press once (Enter, Space, the activate command of a screen reader, or a short tap): the button asks with
 *   `confirmLabel`; a second press confirms, and Esc, moving focus away or waiting five seconds cancels.
 */
export function HoldButton({ children, confirmLabel, doneLabel, hint, progressLabel, holdTime = 1500, resetAfter = 1200, disabled, onConfirm, className }: {
  children: ReactNode
  /** Shown and spoken after the first press, e.g. 「再按一次確認刪除」. */
  confirmLabel: string
  doneLabel: string
  /** Spoken description of the two ways, read with the name of the button. */
  hint: string
  /** Name of the hold progress for assistive technology. */
  progressLabel: string
  holdTime?: number
  resetAfter?: number
  disabled?: boolean
  onConfirm: () => void
  className?: string
}) {
  const [phase, setPhase] = useState<Phase>('idle')
  const phaseRef = useRef<Phase>('idle')
  const button = useRef<HTMLButtonElement>(null)
  const meter = useRef<HTMLSpanElement>(null)
  const gesture = useRef({ pointerId: null as number | null, start: 0, rect: null as DOMRect | null, tap: false, armedAt: 0 })
  const timer = useRef(0)
  const motion = useRef({ raf: 0, p: 0 })
  const hintId = useId()

  const go = (next: Phase) => {
    phaseRef.current = next
    setPhase(next)
  }

  /** Moves the fill to `to` (0..1) over `duration` ms; the progress value follows in quarter steps. */
  const drive = (to: number, duration: number, then?: () => void) => {
    const m = motion.current
    cancelAnimationFrame(m.raf)
    const from = m.p
    const start = performance.now()
    const step = (now: number) => {
      const t = duration > 0 ? Math.min(1, (now - start) / duration) : 1
      m.p = from + (to - from) * t
      button.current?.style.setProperty('--hb-p', m.p.toFixed(4))
      meter.current?.setAttribute('aria-valuenow', String(Math.floor(m.p * 4) * 25))
      if (t < 1) m.raf = requestAnimationFrame(step)
      else then?.()
    }
    m.raf = requestAnimationFrame(step)
  }

  const complete = () => {
    window.clearTimeout(timer.current)
    go('done')
    drive(1, 0)
    onConfirm()
    if (resetAfter > 0) timer.current = window.setTimeout(() => { go('idle'); drive(0, 200) }, resetAfter)
  }

  const cancel = () => {
    if (phaseRef.current !== 'holding' && phaseRef.current !== 'confirm') return
    window.clearTimeout(timer.current)
    go('idle')
    drive(0, 200)
  }
  const cancelRef = useRef(cancel)
  cancelRef.current = cancel

  const onPointerDown = (e: PointerEvent<HTMLButtonElement>) => {
    const g = gesture.current
    // While the button asks for confirmation, any press is the second press.
    g.tap = phaseRef.current === 'confirm'
    if (disabled || e.button !== 0 || !e.isPrimary || g.pointerId !== null || phaseRef.current !== 'idle') return
    g.pointerId = e.pointerId
    g.start = performance.now()
    g.rect = e.currentTarget.getBoundingClientRect()
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* a synthetic pointer has nothing to capture */ }
    go('holding')
    drive(1, holdTime, () => { if (phaseRef.current === 'holding') complete() })
  }

  const endPointer = (e: PointerEvent<HTMLButtonElement>, drifted = false) => {
    const g = gesture.current
    if (e.pointerId !== g.pointerId) return
    g.pointerId = null
    if (phaseRef.current !== 'holding') return
    // A short press is not a failed hold: the click that follows starts the two-press confirmation.
    g.tap = !drifted && performance.now() - g.start < TAP_MS
    cancel()
  }

  const onPointerMove = (e: PointerEvent<HTMLButtonElement>) => {
    const { pointerId, rect: r } = gesture.current
    if (e.pointerId !== pointerId || !r) return
    if (e.clientX < r.left - HIT_PAD || e.clientX > r.right + HIT_PAD || e.clientY < r.top - HIT_PAD || e.clientY > r.bottom + HIT_PAD) endPointer(e, true)
  }

  /** Enter, Space and assistive technology arrive here with detail 0; a pointer click counts only after a short tap. */
  const onClick = (detail: number) => {
    const g = gesture.current
    if (disabled || (detail > 0 && !g.tap)) return
    g.tap = false
    if (phaseRef.current === 'idle') {
      go('confirm')
      g.armedAt = performance.now() + ARM_MS
      timer.current = window.setTimeout(() => cancelRef.current(), CONFIRM_MS)
    } else if (phaseRef.current === 'confirm' && performance.now() >= g.armedAt) {
      complete()
    }
  }

  useEffect(() => {
    if (phase !== 'holding') return undefined
    const stop = () => cancelRef.current()
    const onVisibility = () => { if (document.hidden) stop() }
    window.addEventListener('blur', stop)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      window.removeEventListener('blur', stop)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [phase])

  useEffect(() => {
    const m = motion.current
    return () => {
      window.clearTimeout(timer.current)
      cancelAnimationFrame(m.raf)
    }
  }, [])

  const text = phase === 'done' ? doneLabel : phase === 'confirm' ? confirmLabel : children
  return (
    <span className={cx('sai-hold', className)}>
      <button
        ref={button}
        type="button"
        disabled={disabled}
        className="d-btn d-btn-secondary sai-hold__button"
        data-phase={phase}
        aria-describedby={hintId}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(e) => endPointer(e)}
        onPointerCancel={(e) => endPointer(e, true)}
        onLostPointerCapture={(e) => endPointer(e, true)}
        onClick={(e) => onClick(e.detail)}
        onKeyDown={(e) => { if (e.key === 'Escape' && phaseRef.current === 'confirm') { e.stopPropagation(); cancel() } }}
        onBlur={() => { if (phaseRef.current === 'confirm') cancel() }}
        onContextMenu={(e) => e.preventDefault()}
      >
        <span className="sai-hold__label">{text}</span>
        {/* The fill slides in from the left; its copy of the label slides the other way, so the text stays put and changes colour where the fill covers it. */}
        <span className="sai-hold__fill" aria-hidden="true"><span className="sai-hold__label">{text}</span></span>
      </button>
      <span id={hintId} className="sai-sr">{hint}</span>
      <span ref={meter} className="sai-sr" role="progressbar" aria-label={progressLabel} aria-valuemin={0} aria-valuemax={100} aria-valuenow={0} />
      <span className="sai-sr" role="status">{phase === 'confirm' ? confirmLabel : phase === 'done' ? doneLabel : ''}</span>
    </span>
  )
}
