import type { AnchorHTMLAttributes, ButtonHTMLAttributes } from 'react'
import { cx } from './cx'

const VARIANT = { body: 'd-link-primary', quiet: 'sai-link-quiet', plain: 'd-link-hover sai-link-plain' }

/**
 * A text link. With `href` it is an <a>; without, a <button> that looks the same (an action in running text).
 * `plain` is a heading or a name that is also a link: the text's own colour, underlined only on hover.
 */
export function Link({ variant = 'body', className, ...rest }: { variant?: keyof typeof VARIANT } & (
  | ({ href: string } & AnchorHTMLAttributes<HTMLAnchorElement>)
  | ({ href?: undefined } & ButtonHTMLAttributes<HTMLButtonElement>)
)) {
  const cls = cx('d-link', VARIANT[variant], className)
  return rest.href !== undefined
    ? <a {...rest} className={cls} />
    : <button type="button" {...rest} className={cls} />
}
