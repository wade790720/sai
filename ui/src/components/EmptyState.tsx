import type { ReactNode } from 'react'
import { cx } from './cx'

/** What a list or page shows when it has nothing: a title, one line of explanation, at most one action. */
export function EmptyState({ title, children, action, className }: { title: string; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cx('sai-empty', className)}>
      <p className="sai-empty__title">{title}</p>
      {children && <p className="sai-empty__text">{children}</p>}
      {action && <div className="sai-empty__action">{action}</div>}
    </div>
  )
}
