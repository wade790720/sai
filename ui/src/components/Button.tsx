import type { ButtonHTMLAttributes, Ref } from 'react'
import { cx } from './cx'

export type ButtonVariant = 'primary' | 'secondary' | 'text' | 'danger'

const VARIANT: Record<ButtonVariant, string> = {
  primary: 'd-btn-primary',
  secondary: 'd-btn-secondary',
  text: 'd-btn-ghost',
  danger: 'd-btn-error',
}

/** A button, 32px high. `busy` shows a spinner and ignores presses (a submit button does not submit); the button keeps focus. */
export function Button({ variant = 'secondary', busy, className, children, onClick, ref, ...rest }: {
  variant?: ButtonVariant
  busy?: boolean
  ref?: Ref<HTMLButtonElement>
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      ref={ref}
      className={cx('d-btn', VARIANT[variant], className)}
      aria-busy={busy || undefined}
      aria-disabled={busy || undefined}
      onClick={busy ? (e) => e.preventDefault() : onClick}
    >
      {busy && <span className="d-loading d-loading-spinner d-loading-xs" aria-hidden="true" />}
      {children}
    </button>
  )
}
