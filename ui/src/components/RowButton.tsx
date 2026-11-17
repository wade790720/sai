import type { ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

/**
 * A whole list row that is one button (it opens what the row names). It has no look of its own but the hover
 * ground and the focus ring; the caller's class lays out what is in the row. `aria-current="true"` marks the row of
 * the item that is open now.
 */
export function RowButton({ className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" {...rest} className={cx('sai-row', className)} />
}
