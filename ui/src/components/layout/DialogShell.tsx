import type { CSSProperties, KeyboardEvent, ReactNode, Ref } from 'react'
import { radiusVar, type Radius } from './space'
import './layout.css'

/**
 * Layout shell only: backdrop, panel chrome, header / body / footer spacing.
 * Callers keep focus trap, Esc, and portal behavior themselves.
 */
export function DialogShell({
  children,
  className = '',
  style,
  radius = 14,
  label,
  labelledBy,
  panelRef,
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
  onBackdrop?: () => void
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void
}) {
  return (
    <div
      className="sai-dialog-shell__backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onBackdrop?.()
      }}
    >
      <div
        ref={panelRef}
        className={`sai-dialog-shell${className ? ` ${className}` : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-labelledby={labelledBy}
        style={{ ...style, ['--sai-dialog-radius' as string]: radiusVar(radius) }}
        onKeyDown={onKeyDown}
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
