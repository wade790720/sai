import type { InputHTMLAttributes } from 'react'
import { cx } from './cx'

/** A native radio button: one choice of a group that shares `name`. The caller wraps it in a <label> with its text. */
export function Radio({ checked, onChange, className, ...rest }: {
  checked: boolean
  onChange: () => void
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'checked' | 'onChange' | 'type'>) {
  return <input {...rest} type="radio" checked={checked} onChange={onChange} className={cx('d-radio d-radio-primary', className)} />
}
