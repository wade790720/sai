/**
 * @vitest-environment happy-dom
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import '../../i18n'
import { MarkdownMessage } from './MarkdownMessage'

// happy-dom keeps the list-style shorthand and does not split it into list-style-type.
it('an answer list is numbered, the source list under a cited answer is not', () => {
  const style = document.createElement('style')
  style.textContent = readFileSync(join(__dirname, 'home.css'), 'utf8')
  document.head.append(style)
  const cites = [{ id: '3', title: '來源甲' }, { id: '1', title: '來源乙' }]
  document.body.innerHTML = renderToStaticMarkup(
    <MarkdownMessage content={'步驟：\n\n1. 先做甲\n2. 再做乙\n\n根據 [3] 和 [1]。'} citations={cites as never} />)

  const answerList = document.querySelector('.sai-prose > ol')!
  const sourceList = document.querySelector('.sai-cite-summary ol')!
  expect(sourceList.textContent).toContain('[3]')
  expect(getComputedStyle(answerList).listStyle).toBe('decimal')
  expect(getComputedStyle(sourceList).listStyle).toBe('none')
})
