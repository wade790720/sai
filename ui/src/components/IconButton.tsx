import type { ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

/** A square button that shows only an icon. The label is required: it is the only name the button has. */
export function IconButton({ label, pressed, className, children, ...rest }: {
  label: string
  /** For a toggle (a selected tool, an open panel). Leave out for a plain action. */
  pressed?: boolean
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label'>) {
  return (
    <button type="button" {...rest} aria-label={label} aria-pressed={pressed} className={cx('d-btn d-btn-square d-btn-ghost', className)}>
      {children}
    </button>
  )
}
