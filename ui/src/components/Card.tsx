import type { HTMLAttributes } from 'react'
import { cx } from './cx'

const VARIANT = { plain: 'sai-card', inset: 'sai-card sai-card-inset' }

/** A bordered box for one group of content. `inset` is the quieter box inside another surface. */
export function Card({ variant = 'plain', className, ...rest }: { variant?: keyof typeof VARIANT } & HTMLAttributes<HTMLDivElement>) {
  return <div {...rest} className={cx('d-card d-card-border', VARIANT[variant], className)} />
}
