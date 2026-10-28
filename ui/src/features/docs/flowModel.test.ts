import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { SaiFlow } from './SaiFlow'
import { isFlowKind } from './flowModel'
import { focusedDocs } from './focusedDocs'
describe('focused Docs contracts', () => {
 it('limits custom diagrams to the two authorized models', () => {
  expect(isFlowKind('library')).toBe(true); expect(isFlowKind('memory')).toBe(true)
  expect(isFlowKind('<script>')).toBe(false)
 })
 for (const kind of ['library', 'memory'] as const) for (const english of [true, false]) {
  it(`${kind} has accessible structure and limits in ${english ? 'en' : 'zh-TW'}`, () => {
   const html = renderToStaticMarkup(createElement(SaiFlow, {kind, english}))
   expect(html).toContain('aria-labelledby='); expect(html.match(/<li>/g)).toHaveLength(4)
   expect(html).toContain(english ? 'Conceptual model' : '概念模型')
   if (kind === 'library') expect(html).toContain('02 Understand + 03 Classify + 04 Connect')
   expect(html).toContain(kind === 'library' ? 'Govern' : english ? 'Explicit human decision' : '本人明確確認')
  })
 }
 it('provides English text and source provenance for exactly two pages', () => {
  expect(Object.keys(focusedDocs)).toEqual(['sources-library', 'memory-learning'])
  expect(focusedDocs['memory-learning'].en).toContain('silence is not confirmation')
  expect(focusedDocs['memory-learning'].en).toContain('Keep statements, observations, hypotheses and confirmation distinct')
  expect(focusedDocs['memory-learning'].en).toContain('Repetition does not turn a hypothesis into a confirmed fact')
  expect(focusedDocs['sources-library'].en).toContain('not seven standalone features')
 })
})
