import type { ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

/**
 * A square button that shows only an icon. The label is required: it is the only name the button has.
 * `primary` is the one main action of a form whose label would repeat what the icon says (send).
 */
export function IconButton({ label, pressed, variant = 'ghost', className, children, ...rest }: {
  label: string
  variant?: 'ghost' | 'primary'
  /** For a toggle (a selected tool, an open panel). Leave out for a plain action. */
  pressed?: boolean
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'aria-label'>) {
  return (
    <button type="button" {...rest} aria-label={label} aria-pressed={pressed} className={cx('d-btn d-btn-square', variant === 'primary' ? 'd-btn-primary' : 'd-btn-ghost', className)}>
      {children}
    </button>
  )
}
