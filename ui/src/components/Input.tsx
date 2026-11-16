import type { InputHTMLAttributes } from 'react'
import { cx } from './cx'

/** A one-line text field. `invalid` marks an error (aria-invalid); the caller shows the message. */
export function Input({ variant = 'text', invalid, className, ...rest }: {
  variant?: 'text' | 'password' | 'search'
  invalid?: boolean
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  return <input {...rest} type={variant} aria-invalid={invalid || undefined} className={cx('d-input', className)} />
}
