import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { layerRoot } from './cx'
import { IconButton } from './IconButton'
import { DialogShell } from './layout/DialogShell'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * A modal dialog. While it is open, Tab and Shift+Tab stay inside it, Escape and a press on the backdrop close it,
 * and on close the focus goes back to the control that opened it.
 */
export function Dialog({ open, onClose, title, closeLabel, variant = 'center', footer, children }: {
  open: boolean
  onClose: () => void
  title: string
  /** The name of the close button. */
  closeLabel: string
  variant?: 'center' | 'drawer'
  footer?: ReactNode
  children: ReactNode
}) {
  const panel = useRef<HTMLDivElement>(null)
  const titleId = useId()

  useEffect(() => {
    if (!open) return
    const opener = document.activeElement as HTMLElement | null
    const el = panel.current
    // The first field or button of the body; the close button (in the header) only when the body has none.
    const first = el?.querySelector<HTMLElement>(`.sai-dialog-shell__body :is(${FOCUSABLE})`) ?? el?.querySelector<HTMLElement>(FOCUSABLE)
    first?.focus()
    return () => opener?.focus?.()
  }, [open])

  useEffect(() => {
    if (!open) return
    // On the document, not the panel: a press on the panel's empty space leaves the focus on <body>, and the
    // next Tab must still come back in. The bubble phase lets an open list inside the dialog take Escape first.
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
        return
      }
      if (e.key !== 'Tab') return
      const all = [...(panel.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])]
      const at = all.indexOf(document.activeElement as HTMLElement)
      // Between the two ends the browser's own Tab order applies.
      if (at > 0 && at < all.length - 1) return
      if (at === 0 && !e.shiftKey && all.length > 1) return
      if (at === all.length - 1 && e.shiftKey && all.length > 1) return
      e.preventDefault()
      ;(e.shiftKey ? all[all.length - 1] : all[0])?.focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  return createPortal(
    <DialogShell panelRef={panel} labelledBy={titleId} drawer={variant === 'drawer'} onBackdrop={onClose}>
      <DialogShell.Header>
        <h2 id={titleId} className="sai-dialog-shell__title">{title}</h2>
        <IconButton label={closeLabel} onClick={onClose}><X size={16} aria-hidden="true" /></IconButton>
      </DialogShell.Header>
      <DialogShell.Body>{children}</DialogShell.Body>
      {footer && <DialogShell.Footer>{footer}</DialogShell.Footer>}
    </DialogShell>,
    layerRoot(),
  )
}
