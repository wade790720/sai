import type { HTMLAttributes } from 'react'
import { cx } from './cx'

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'error'

const TONE: Record<BadgeTone, string> = {
  neutral: '',
  accent: 'd-badge-primary',
  success: 'd-badge-success',
  warning: 'd-badge-warning',
  error: 'd-badge-error',
}

/** A small label for a state or a kind. It is text, not a control. `dashed` is a state that is not settled (waiting, none yet). */
export function Badge({ tone = 'neutral', dashed, className, ...rest }: { tone?: BadgeTone; dashed?: boolean } & HTMLAttributes<HTMLSpanElement>) {
  return <span {...rest} className={cx('d-badge d-badge-soft', TONE[tone], dashed && 'sai-badge-dashed', className)} />
}
