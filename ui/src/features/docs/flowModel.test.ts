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
   expect(html).toContain('aria-labelledby='); expect(html.match(/<li>/g)).toHaveLength(kind === 'library' ? 4 : 5)
   if (kind === 'library') expect(html).toContain(english ? 'Conceptual model' : '概念模型')
   if (kind === 'library') expect(html).toContain('02 Understand + 03 Classify + 04 Connect')
   if (kind === 'library') expect(html).toContain('Govern')
   else {
    const layers = ['Evidence Layer', 'Inference Layer', 'Prediction Layer', 'Validation Layer']
    for (const layer of layers) expect(html).toContain(layer)
    expect(layers.map(layer => html.indexOf(layer))).toEqual(layers.map(layer => html.indexOf(layer)).sort((a,b) => a-b))
    expect(html).toContain(english ? 'Continuous feedback to the Evidence and Inference layers' : '持續回饋到證據與推論層')
    expect(html).not.toContain('sai-flow__continuing')
    expect(html).not.toContain('sai-flow__principle')
    expect(html).not.toContain('sai-flow__note')
   }
  })
 }
 it('provides English text and source provenance for the focused handbook pages', () => {
  expect(Object.keys(focusedDocs)).toEqual(['sources-library', 'personal-context', 'architecture-atlas'])
  expect(focusedDocs['personal-context'].en).toContain('silence is not confirmation')
  expect(focusedDocs['personal-context'].en).toContain('Keep statements, observations, hypotheses and confirmation distinct')
  expect(focusedDocs['personal-context'].en).toContain('Repetition does not turn a hypothesis into a confirmed fact')
  expect(focusedDocs['sources-library'].en).toContain('not seven standalone features')
 })
})
