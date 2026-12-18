import { HOME_NEXT_PATH } from '../sai-home/paths'

export const VIRTUAL_BASE = HOME_NEXT_PATH === '/' ? '/docs' : `${HOME_NEXT_PATH}/docs`

export function v4DocsHref(to: string): string {
  const legacy = '/next/docs'
  const prefix = to.startsWith(legacy) ? legacy : to.startsWith(VIRTUAL_BASE) ? VIRTUAL_BASE : to.startsWith('/docs') ? '/docs' : null
  if (!prefix) return to
  const hashAt = to.indexOf('#')
  const inner = (hashAt < 0 ? to : to.slice(0, hashAt)).slice(prefix.length)
  if (inner && !/^[/?]/.test(inner)) return to
  const doc = inner.startsWith('?') ? `/${inner}` : inner || '/'
  return `${HOME_NEXT_PATH}?view=docs&doc=${encodeURIComponent(doc)}${hashAt < 0 ? '' : to.slice(hashAt)}`
}

export function docsLocation(doc: string | null, hash: string) {
  const inner = doc && doc.startsWith('/') ? doc : '/'
  const q = inner.indexOf('?')
  const path = (q < 0 ? inner : inner.slice(0, q)).replace(/\/+$/, '')
  return { pathname: VIRTUAL_BASE + path, search: q < 0 ? '' : inner.slice(q), hash }
}

export function docsRoute(pathname: string): string {
  return pathname.slice(VIRTUAL_BASE.length).split('/')[1] || ''
}
