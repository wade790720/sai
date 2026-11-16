import type { CSSProperties } from 'react'
import { cx } from './cx'

/** A grey box in the place of content that is loading. Put aria-busy on the region it stands in. */
export function Skeleton({ width, height = 14, className }: { width?: CSSProperties['width']; height?: CSSProperties['height']; className?: string }) {
  return <span aria-hidden="true" className={cx('d-skeleton', className)} style={{ display: 'block', width, height }} />
}
