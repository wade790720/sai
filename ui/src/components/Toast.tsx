import type { ReactNode } from 'react'
import { cx } from './cx'

/** A short notice. An error is announced at once (role="alert"); the rest wait their turn (role="status"). */
export function Toast({ tone = 'info', className, children }: { tone?: 'info' | 'error'; className?: string; children: ReactNode }) {
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={cx('d-alert d-alert-soft sai-toast', tone === 'error' && 'd-alert-error', className)}>
      {children}
    </div>
  )
}
