import type { ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

/** The one switch: 36x20, accent colour. Space and Enter toggle it (a native button). */
export function Switch({ checked, onChange, label, className, ...rest }: {
  checked: boolean
  onChange: (checked: boolean) => void
  /** The accessible name, when no visible <label> points at the switch. */
  label?: string
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onChange' | 'role' | 'type'>) {
  return (
    <button
      {...rest}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={cx('d-toggle d-toggle-accent', className)}
      onClick={() => onChange(!checked)}
    />
  )
}
