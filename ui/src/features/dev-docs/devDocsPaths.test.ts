import { describe, expect, it } from 'vitest'
import { docsLocation, docsRoute, v4DocsHref } from './devDocsPaths'

describe('dev docs paths', () => {
  it('maps old portal links into the V4 shell', () => {
    expect(v4DocsHref('/docs')).toBe('/next?view=docs&doc=%2F')
    expect(v4DocsHref('/docs/handbook/what-is-sai')).toBe('/next?view=docs&doc=%2Fhandbook%2Fwhat-is-sai')
    expect(v4DocsHref('/docs/spec?source=1')).toBe('/next?view=docs&doc=%2Fspec%3Fsource%3D1')
    expect(v4DocsHref('/docs?view=system')).toBe('/next?view=docs&doc=%2F%3Fview%3Dsystem')
    expect(v4DocsHref('/next/docs/handbook/x#a-b')).toBe('/next?view=docs&doc=%2Fhandbook%2Fx#a-b')
  })

  it('leaves other links alone', () => {
    expect(v4DocsHref('/map')).toBe('/map')
    expect(v4DocsHref('/docsfoo')).toBe('/docsfoo')
    expect(v4DocsHref('https://example.com/docs')).toBe('https://example.com/docs')
  })

  it('round-trips through the doc parameter', () => {
    const doc = new URL(`http://x${v4DocsHref('/docs/spec?source=1')}`).searchParams.get('doc')
    expect(docsLocation(doc, '#h')).toEqual({ pathname: '/next/docs/spec', search: '?source=1', hash: '#h' })
    expect(docsLocation(null, '')).toEqual({ pathname: '/next/docs', search: '', hash: '' })
    expect(docsLocation('/?view=system', '')).toEqual({ pathname: '/next/docs', search: '?view=system', hash: '' })
    expect(docsLocation('javascript:x', '').pathname).toBe('/next/docs')
  })

  it('names the route of a virtual path', () => {
    expect(docsRoute('/next/docs')).toBe('')
    expect(docsRoute('/next/docs/handbook/what-is-sai')).toBe('handbook')
    expect(docsRoute('/next/docs/state')).toBe('state')
  })
})
