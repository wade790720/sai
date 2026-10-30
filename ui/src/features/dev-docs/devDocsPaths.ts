import { HOME_NEXT_PATH } from '../sai-home/paths'

/** The docs routes match against this pathname. The shell is at /, so the virtual base is /docs. */
export const VIRTUAL_BASE = HOME_NEXT_PATH === '/' ? '/docs' : `${HOME_NEXT_PATH}/docs`

/**
 * An old-portal path (/docs/…, or a virtual /docs/… or /next/docs/…) as a V4 link:
 * /docs/spec?source=1#x -> /?view=docs&doc=%2Fspec%3Fsource%3D1#x. Other paths are unchanged.
 */
export function v4DocsHref(to: string): string {
  const legacy = '/next/docs'
  const prefix = to.startsWith(legacy) ? legacy : to.startsWith(VIRTUAL_BASE) ? VIRTUAL_BASE : to.startsWith('/docs') ? '/docs' : null
  if (!prefix) return to
  const hashAt = to.indexOf('#')
  const inner = (hashAt < 0 ? to : to.slice(0, hashAt)).slice(prefix.length)
  if (inner && !/^[/?]/.test(inner)) return to // /docsfoo is not a docs path
  const doc = inner.startsWith('?') ? `/${inner}` : inner || '/'
  return `${HOME_NEXT_PATH}?view=docs&doc=${encodeURIComponent(doc)}${hashAt < 0 ? '' : to.slice(hashAt)}`
}

/** The `doc` parameter as the location the docs routes match. */
export function docsLocation(doc: string | null, hash: string) {
  const inner = doc && doc.startsWith('/') ? doc : '/'
  const q = inner.indexOf('?')
  const path = (q < 0 ? inner : inner.slice(0, q)).replace(/\/+$/, '')
  return { pathname: VIRTUAL_BASE + path, search: q < 0 ? '' : inner.slice(q), hash }
}

/** The docs route of a virtual pathname: '' for the overview, else 'spec', 'handbook', … */
export function docsRoute(pathname: string): string {
  return pathname.slice(VIRTUAL_BASE.length).split('/')[1] || ''
}
