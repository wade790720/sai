import type { InputHTMLAttributes, Ref } from 'react'
import { cx } from './cx'

/** A one-line text field. `invalid` marks an error (aria-invalid); the caller shows the message. */
export function Input({ variant = 'text', invalid, className, ref, ...rest }: {
  variant?: 'text' | 'password' | 'search'
  invalid?: boolean
  ref?: Ref<HTMLInputElement>
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  return <input {...rest} ref={ref} type={variant} aria-invalid={invalid || undefined} className={cx('d-input', className)} />
}
