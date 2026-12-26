import type { AnchorHTMLAttributes, ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

const VARIANT = { body: 'd-link-primary', quiet: 'sai-link-quiet', plain: 'sai-link-plain' }

/**
 * A text link. With `href` it is an <a>; without, a <button> that looks the same (an action in running text).
 * Every variant is underlined only on hover and on keyboard focus: a screen with many links stays calm.
 * `plain` is a heading or a name that is also a link: the text's own colour.
 */
export function Link({ variant = 'body', className, children, ...rest }: { variant?: keyof typeof VARIANT } & (
  | ({ href: string } & AnchorHTMLAttributes<HTMLAnchorElement>)
  | ({ href?: undefined } & ButtonHTMLAttributes<HTMLButtonElement>)
)) {
  const cls = cx('d-link d-link-hover', VARIANT[variant], className)
  return rest.href !== undefined
    ? <a {...rest} className={cls}>{children}</a>
    : <button type="button" {...rest} className={cls}>{children}</button>
}
