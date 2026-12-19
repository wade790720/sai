/**
 * @vitest-environment happy-dom
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it } from 'vitest'
import '../../i18n'
import type { Citation, ResearchSummary } from '../../lib/runtimeApi'
import { ResearchCard } from './ResearchPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const run: ResearchSummary = {
  research_run_id: 'r1',
  state: 'COMPLETED',
  limitations: [],
  sources: [1, 2, 3, 4, 5, 6, 7].map((n) => ({
    cite_id: `S${n}`,
    title: `來源${n}`,
    state: 'ACQUIRED_CURRENT_RUN',
  })),
  claims: [
    {
      claim: '結論',
      status: 'SUPPORTED',
      cite_ids: ['S4'],
      supporting: [{ cite_id: 'S4', quote: '第四份摘錄', quote_found: true, relation: 'SUPPORTS' }],
    },
  ],
}

const citations: Citation[] = [
  { cite_id: 'S4', id: '1', display_id: '1', title: '來源4' },
  { cite_id: 'S5', id: '2', display_id: '2', title: '來源5' },
]

let root: Root | null = null
let host: HTMLElement | null = null
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

it('a research card uses the answer numbers, and uncited rows show no colliding number', () => {
  const html = renderToStaticMarkup(<ResearchCard run={run} citations={citations} />)
  expect(html).toContain('[1]')
  expect(html).toContain('[2]')
  expect(html).toContain('來源1')
  expect(html).toContain('來源4')
  expect(html).not.toContain('[S1]')
  expect(html).not.toContain('[S4]')
  expect(html).not.toContain('[S5]')
  expect(html).not.toMatch(/\[S\d+\]/)
})

it('research evidence uses the answer number, not the catalog id', () => {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => {
    root?.render(<ResearchCard run={run} citations={citations} />)
  })
  const claim = host.querySelector<HTMLButtonElement>('.sai-research__claim-head')
  act(() => {
    claim?.click()
  })
  expect(host.textContent).toContain('[1]')
  expect(host.textContent).toContain('第四份摘錄')
  expect(host.textContent).not.toContain('[S4]')
})
