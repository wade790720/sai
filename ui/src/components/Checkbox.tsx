import { useEffect, useRef, type InputHTMLAttributes } from 'react'
import { cx } from './cx'

/** A native checkbox. `indeterminate` draws the half-checked mark (some of a group is checked). */
export function Checkbox({ checked, onChange, indeterminate = false, label, className, ...rest }: {
  checked: boolean
  onChange: (checked: boolean) => void
  indeterminate?: boolean
  /** The accessible name, when no visible <label> wraps the checkbox. */
  label?: string
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'checked' | 'onChange' | 'type'>) {
  const ref = useRef<HTMLInputElement>(null)
  // indeterminate is a DOM property only; there is no HTML attribute for it.
  useEffect(() => { if (ref.current) ref.current.indeterminate = indeterminate }, [indeterminate])
  return (
    <input
      {...rest}
      ref={ref}
      type="checkbox"
      checked={checked}
      aria-label={label}
      className={cx('d-checkbox d-checkbox-primary', className)}
      onChange={(e) => onChange(e.target.checked)}
    />
  )
}
