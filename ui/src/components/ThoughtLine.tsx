/*
 * Adapted from React Bits "ThoughtLine" (https://reactbits.dev/micro/thought-line, registry ThoughtLine-TS-CSS).
 * Copyright (c) 2026 David Haz. MIT + Commons Clause License Condition v1.0:
 * full text in REACT-BITS-LICENSE.md (source: https://github.com/DavidHDev/react-bits/blob/main/LICENSE.md).
 * Changed for Sai: Sai tokens, lucide icons, CSS keyframes instead of the `motion` package, text from the caller,
 * a visible focus ring, both reduced-motion switches, opacity and transform only (no shimmer, blur or height fold).
 */
import { useEffect, useId, useRef, useState } from 'react'
import { Check, ChevronDown, Sparkles } from 'lucide-react'
import { cx } from './cx'

const clock = (ds: number) => (ds < 600 ? `${(ds / 10).toFixed(1)}s` : `${Math.floor(ds / 600)}m ${((ds % 600) / 10).toFixed(1)}s`)

/**
 * The 「思考中」 line: a breathing label and a live clock while `working`; then the done label and the time it took.
 * With `steps`, the line is a button that opens and closes the list of steps.
 * `announce` builds the sentence a screen reader hears when the work ends (it gets the seconds).
 */
export function ThoughtLine({ working, label, doneLabel, announce, steps = [], elapsed, className }: {
  working: boolean
  label: string
  doneLabel: string
  announce: (seconds: number) => string
  steps?: string[]
  /** Seconds to show instead of the live clock (a finished turn loaded from history). */
  elapsed?: number
  className?: string
}) {
  const [open, setOpen] = useState(working)
  const [said, setSaid] = useState(working ? label : announce(elapsed ?? 0))
  const timer = useRef<HTMLSpanElement>(null)
  const ds = useRef(Math.round((elapsed ?? 0) * 10))
  const traceId = useId()
  const hasTrace = steps.length > 0

  useEffect(() => {
    const paint = (next: number) => {
      ds.current = next
      if (timer.current) timer.current.textContent = clock(next)
    }
    if (elapsed != null) return paint(Math.round(elapsed * 10))
    if (!working) return undefined
    const startedAt = performance.now()
    paint(0)
    const id = setInterval(() => paint(Math.floor((performance.now() - startedAt) / 100)), 100)
    return () => clearInterval(id)
  }, [working, elapsed])

  // The steps are open while Sai works and fold away when it ends; the screen reader hears one sentence at each change, not every tick.
  useEffect(() => {
    setOpen(working)
    setSaid(working ? label : announce(ds.current / 10))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [working])

  const head = (
    <>
      <span className="sai-thought__glyph" aria-hidden="true"><Sparkles size={14} /></span>
      {/* The key remounts the label when the state changes, so the new text fades in. */}
      <span key={String(working)} className="sai-thought__text" aria-hidden="true">{working ? label : doneLabel}</span>
      <span ref={timer} className="sai-thought__timer" aria-hidden="true">{clock(ds.current)}</span>
      {hasTrace && <span className="sai-thought__chevron" aria-hidden="true"><ChevronDown size={14} /></span>}
      <span className="sai-sr" role="status">{said}</span>
    </>
  )

  return (
    <div className={cx('sai-thought', className)} data-working={working || undefined} data-open={(open && hasTrace) || undefined}>
      {hasTrace
        ? <button type="button" className="sai-thought__head" aria-expanded={open} aria-controls={traceId} onClick={() => setOpen((v) => !v)}>{head}</button>
        : <div className="sai-thought__head">{head}</div>}
      {hasTrace && (
        <ol id={traceId} className="sai-thought__steps" hidden={!open}>
          {steps.map((text, i) => {
            const done = !working || i < steps.length - 1
            return (
              <li key={`${i}-${text}`} className="sai-thought__step" data-done={done || undefined}>
                <span className="sai-thought__mark" aria-hidden="true">{done ? <Check size={12} /> : <i className="sai-thought__pulse" />}</span>
                {text}
              </li>
            )
          })}
        </ol>
      )}
    </div>
  )
}
