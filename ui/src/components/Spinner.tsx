import { cx } from './cx'

const SIZE = { sm: 'd-loading-sm', md: 'd-loading-md' }

/** A loading mark. The label is what a screen reader hears; there is no visible text. */
export function Spinner({ label, size = 'md', className }: { label: string; size?: keyof typeof SIZE; className?: string }) {
  return <span role="status" aria-label={label} className={cx('d-loading d-loading-spinner', SIZE[size], className)} />
}
