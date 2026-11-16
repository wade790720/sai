import { cloneElement, useId, useRef, useState, type ReactElement } from 'react'
import { createPortal } from 'react-dom'
import { layerRoot } from './cx'
import { usePopStyle } from './Listbox'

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
  const anchor = useRef<HTMLSpanElement>(null)
  const id = useId()
  // ponytail: the hint starts at the control's left edge (placePop); centre it if a design asks for that.
  const { width: _w, maxHeight: _h, ...style } = usePopStyle(open, anchor, side === 'top' ? 'up' : 'down')
  return (
    <span
      ref={anchor}
      className="sai-tooltip-anchor"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }}
    >
      {cloneElement(children, { 'aria-describedby': open ? id : undefined })}
      {open && createPortal(<div role="tooltip" id={id} className="sai-tooltip" style={style}>{label}</div>, layerRoot())}
    </span>
  )
}
