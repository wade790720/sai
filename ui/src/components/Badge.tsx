import type { ReactNode } from 'react'
import { cx } from './cx'

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'error'

const TONE: Record<BadgeTone, string> = {
  neutral: '',
  accent: 'd-badge-primary',
  success: 'd-badge-success',
  warning: 'd-badge-warning',
  error: 'd-badge-error',
}

/** A small label for a state or a kind. It is text, not a control. */
export function Badge({ tone = 'neutral', className, children }: { tone?: BadgeTone; className?: string; children: ReactNode }) {
  return <span className={cx('d-badge d-badge-soft', TONE[tone], className)}>{children}</span>
}
