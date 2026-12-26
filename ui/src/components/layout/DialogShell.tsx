import type { CSSProperties, KeyboardEvent, ReactNode, Ref } from 'react'
import { radiusVar, type Radius } from './space'
import './layout.css'

/**
 * Layout shell only: backdrop, panel chrome, header / body / footer spacing.
 * Focus trap, Esc and portal are not here: components/Dialog adds them; a caller that uses the shell alone keeps its own.
 */
export function DialogShell({
  children,
  className = '',
  style,
  radius = 14,
  label,
  labelledBy,
  panelRef,
  drawer = false,
  onBackdrop,
  onKeyDown,
}: {
  children: ReactNode
  className?: string
  style?: CSSProperties
  radius?: Radius
  label?: string
  labelledBy?: string
  panelRef?: Ref<HTMLDivElement>
  /** A full-height panel on the right edge instead of a centred one. */
  drawer?: boolean
  onBackdrop?: () => void
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void
}) {
  return (
    // A press here is the pointer's extra way out; the keyboard's is Escape or the close button inside.
    <div
      role="presentation"
      className={`sai-dialog-shell__backdrop${drawer ? ' sai-dialog-shell__backdrop--drawer' : ''}`}
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return
        // The press's default action would move the focus to <body> after the dialog gave it back to its opener.
        event.preventDefault()
        onBackdrop?.()
      }}
      onKeyDown={onKeyDown}
    >
      <div
        ref={panelRef}
        className={`sai-dialog-shell${drawer ? ' sai-dialog-shell--drawer' : ''}${className ? ` ${className}` : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-labelledby={labelledBy}
        style={{ ...style, ['--sai-dialog-radius' as string]: radiusVar(radius) }}
      >
        {children}
      </div>
    </div>
  )
}

DialogShell.Header = function DialogShellHeader({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return <div className={`sai-dialog-shell__header${className ? ` ${className}` : ''}`}>{children}</div>
}

DialogShell.Body = function DialogShellBody({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return <div className={`sai-dialog-shell__body${className ? ` ${className}` : ''}`}>{children}</div>
}

DialogShell.Footer = function DialogShellFooter({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return <div className={`sai-dialog-shell__footer${className ? ` ${className}` : ''}`}>{children}</div>
}
