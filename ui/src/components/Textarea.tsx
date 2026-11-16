import type { TextareaHTMLAttributes } from 'react'
import { cx } from './cx'

/** A multi-line text field. `invalid` marks an error (aria-invalid); the caller shows the message. */
export function Textarea({ invalid, className, ...rest }: { invalid?: boolean } & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...rest} aria-invalid={invalid || undefined} className={cx('d-textarea', className)} />
}
