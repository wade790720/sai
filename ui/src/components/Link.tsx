import type { AnchorHTMLAttributes, ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

const VARIANT = { body: 'd-link-primary', quiet: 'sai-link-quiet' }

/** A text link. With `href` it is an <a>; without, a <button> that looks the same (an action in running text). */
export function Link({ variant = 'body', className, ...rest }: { variant?: keyof typeof VARIANT } & (
  | ({ href: string } & AnchorHTMLAttributes<HTMLAnchorElement>)
  | ({ href?: undefined } & ButtonHTMLAttributes<HTMLButtonElement>)
)) {
  const cls = cx('d-link', VARIANT[variant], className)
  return rest.href !== undefined
    ? <a {...rest} className={cls} />
    : <button type="button" {...rest} className={cls} />
}
