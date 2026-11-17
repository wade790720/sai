import type { InputHTMLAttributes, ReactNode, Ref } from 'react'
import { cx } from './cx'

/**
 * A one-line field. `invalid` marks an error (aria-invalid); the caller shows the message.
 * With `icon` (a search glass) the field is a <label> around the mark and the input; `className` goes to that label.
 */
export function Input({ variant = 'text', invalid, icon, className, ref, ...rest }: {
  variant?: 'text' | 'password' | 'search' | 'number'
  invalid?: boolean
  icon?: ReactNode
  ref?: Ref<HTMLInputElement>
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const field = <input {...rest} ref={ref} type={variant} aria-invalid={invalid || undefined} className={icon ? undefined : cx('d-input', className)} />
  // ponytail: the error colour reads aria-invalid on the element with d-input; a field with an icon does not show it yet.
  return icon ? <label className={cx('d-input', className)}>{icon}{field}</label> : field
}
