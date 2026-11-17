import type { Ref, TextareaHTMLAttributes } from 'react'
import { cx } from './cx'

/**
 * A multi-line text field. `invalid` marks an error (aria-invalid); the caller shows the message.
 * `bare` has no border, ground or ring of its own: the box around it draws them (the chat input and its tools).
 */
export function Textarea({ invalid, bare, className, ref, ...rest }: {
  invalid?: boolean
  bare?: boolean
  ref?: Ref<HTMLTextAreaElement>
} & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} ref={ref} aria-invalid={invalid || undefined} className={cx('d-textarea', bare && 'sai-textarea-bare', className)} />
}
