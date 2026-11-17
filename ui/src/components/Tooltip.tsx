import { cloneElement, useEffect, useId, useRef, useState, type ReactElement } from 'react'
import { createPortal } from 'react-dom'
import { layerRoot } from './cx'
import { usePopStyle } from './Listbox'

/** The first hint waits this long, so a pointer passing over a row of controls does not flash hints. */
export const TOOLTIP_DELAY_MS = 500
/** For this long after a hint closes, the next hint shows at once (the hints are "warm"). */
export const TOOLTIP_WARM_MS = 300

// One clock for every Tooltip: moving from one control to the next keeps the hints warm.
let lastClosed = Number.NEGATIVE_INFINITY

/**
 * A short hint for one control. It shows on hover and on keyboard focus, and Escape hides it.
 * The control is described by it (aria-describedby); the control still needs its own name.
 */
export function Tooltip({ label, side = 'top', children }: {
  label: string
  side?: 'top' | 'bottom'
  /** The one control the hint is about. */
  children: ReactElement<{ 'aria-describedby'?: string }>
}) {
  const [open, setOpen] = useState(false)
  const wait = useRef<number | undefined>(undefined)
  const anchor = useRef<HTMLSpanElement>(null)
  const id = useId()
  // ponytail: the hint starts at the control's left edge (placePop); centre it if a design asks for that.
  const { width: _w, maxHeight: _h, ...style } = usePopStyle(open, anchor, side === 'top' ? 'up' : 'down')

  const show = () => {
    window.clearTimeout(wait.current)
    const since = performance.now() - lastClosed
    if (since >= 0 && since < TOOLTIP_WARM_MS) setOpen(true)
    else wait.current = window.setTimeout(() => setOpen(true), TOOLTIP_DELAY_MS)
  }
  const hide = () => {
    window.clearTimeout(wait.current)
    if (open) lastClosed = performance.now()
    setOpen(false)
  }
  useEffect(() => () => window.clearTimeout(wait.current), [])

  return (
    <span
      ref={anchor}
      className="sai-tooltip-anchor"
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      onKeyDown={(e) => { if (e.key === 'Escape') hide() }}
    >
      {cloneElement(children, { 'aria-describedby': open ? id : undefined })}
      {open && createPortal(<div role="tooltip" id={id} className="sai-tooltip" style={style}>{label}</div>, layerRoot())}
    </span>
  )
}
