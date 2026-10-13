import type { HandbookBundle } from './types'
export type HandbookLink = { kind: 'route'; to: string } | { kind: 'unchanged' } | { kind: 'unavailable' }
/** Resolve narrative file links through metadata; never infer IDs from filenames. */
export function resolveHandbookLink(href: string | undefined, activePath: string | undefined, pages: HandbookBundle['pages']): HandbookLink {
  if (!href || !activePath || /^(?:[a-z][a-z\d+.-]*:|\/\/|\/)/i.test(href)) return { kind: 'unchanged' }
  const hashAt = href.indexOf('#'), beforeHash = hashAt < 0 ? href : href.slice(0, hashAt), hash = hashAt < 0 ? '' : href.slice(hashAt)
  const queryAt = beforeHash.indexOf('?'), rawPath = queryAt < 0 ? beforeHash : beforeHash.slice(0, queryAt), query = queryAt < 0 ? '' : beforeHash.slice(queryAt)
  if (rawPath && !/\.md$/i.test(rawPath)) return { kind: 'unchanged' }
  let relative: string
  try { relative = decodeURIComponent(rawPath) } catch { return { kind: 'unavailable' } }
  if ((relative.includes('\\') || relative.includes('\0')) || relative.startsWith('/')) return { kind: 'unavailable' }
  const segments = rawPath ? activePath.split('/').slice(0, -1) : []
  for (const segment of (rawPath ? relative : activePath).split('/')) {
    if (!segment || segment === '.') continue
    if (segment === '..') { if (!segments.length) return { kind: 'unavailable' }; segments.pop() }
    else segments.push(segment)
  }
  const target = Object.values(pages).find(page => page.path.replace(/\\/g, '/') === segments.join('/'))
  if (!target || target.missing) return { kind: 'unavailable' }
  return { kind: 'route', to: `/docs/handbook/${encodeURIComponent(target.id)}${query}${hash}` }
}

