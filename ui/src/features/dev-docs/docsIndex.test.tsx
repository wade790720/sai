/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { documentOutline } from '../docs/headingIds'
import type { DocsBundle } from '../docs/types'
import { DevDocsView } from './DevDocsView'
import { docsHits } from './docsIndex'

// The real bundle with five of each list that grows with every ticket, so the pages do not get slower to draw.
vi.mock('../../generated/docs.bundle.json', async (original) => {
  const { default: real } = await original<{ default: DocsBundle & { decisions: unknown[]; lessons: unknown[]; roadmap: { nodes: unknown[] } } }>()
  const few = <T,>(list: T[]) => list.slice(0, 5)
  return { default: { ...real, decisions: few(real.decisions), lessons: few(real.lessons), roadmap: { ...real.roadmap, nodes: few(real.roadmap.nodes) } } }
})

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const body = '# Page\n\n## Same\n\ntext\n\n## Same\n\n### Deep `one`\n\n#### Too deep\n'
const bundle = {
  handbook: {
    sections: [],
    pages: {
      p1: { id: 'p1', title: 'Page', path: 'x/p1.md', body, source_path: 'docs/handbook/x/p1.md', line: 1, headings: [
        { title: 'Page', level: 1, line: 1 },
        { title: 'Same', level: 2, line: 3 },
        { title: 'Same', level: 2, line: 7 },
        { title: 'Deep one', level: 3, line: 9 },
        { title: 'Too deep', level: 4, line: 11 },
      ] },
      gone: { id: 'gone', title: 'Gone', path: 'x/gone.md', body: '', missing: true },
    },
  },
} as unknown as DocsBundle

describe('Ctrl+K docs index', () => {
  const hits = docsHits(bundle)

  it('lists the reference views, each page and its level 2-3 headings with the source file', () => {
    expect(hits.map((h) => h.key)).toEqual([
      'docs:roadmap', 'docs:spec', 'docs:decisions', 'docs:state', 'docs:development', 'docs:learning', 'docs:packages',
      'docs:p1', 'docs:p1:3', 'docs:p1:7', 'docs:p1:9',
    ])
    expect(hits.find((h) => h.key === 'docs:p1:9')).toMatchObject({ label: 'Page › Deep one', source: 'p1.md:9' })
    expect(hits.find((h) => h.key === 'docs:spec')?.source).toBe('SPEC.yaml')
  })

  it('opens a heading at the same anchor HandbookView renders', () => {
    const ids = documentOutline(body).filter((h) => h.level === 2 || h.level === 3).map((h) => h.id)
    const anchors = hits.filter((h) => h.key.startsWith('docs:p1:')).map((h) => decodeURIComponent(h.path.split('#')[1]))
    expect(anchors).toEqual(ids)
    expect(hits.find((h) => h.key === 'docs:p1')?.path).toBe('/?view=docs&doc=%2Fhandbook%2Fp1')
  })

  it('gives Ctrl+Enter an editor link at the heading line', () => {
    expect(hits.find((h) => h.key === 'docs:p1:7')?.editor).toMatch(/^cursor:\/\/file\/.*docs\/handbook\/x\/p1\.md:7$/)
  })

  it.each(hits.filter((h) => !h.key.startsWith('docs:p1')))('$key opens a page of the portal', async ({ path }) => {
    const host = document.createElement('div')
    const root = createRoot(host)
    await act(async () => { root.render(<MemoryRouter initialEntries={[path]}><DevDocsView /></MemoryRouter>) })
    expect(host.querySelector('nav [aria-current="page"]')).not.toBeNull()
    act(() => root.unmount())
  })
})
