/**
 * @vitest-environment happy-dom
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import { LibrarySourceContext } from './citationTitle'
import { MarkdownMessage } from './MarkdownMessage'

const html = () => renderToStaticMarkup(<MarkdownMessage content="答案 [1]" citations={[{ id: '1', title: '一份來源' } as never]} />)

describe('citation list heading', () => {
  afterEach(() => i18n.changeLanguage('zh-TW'))

  it('zh-TW shows the Chinese heading and label', async () => {
    await i18n.changeLanguage('zh-TW')
    const page = html()
    expect(page).toContain('aria-label="來源"')
    expect(page).toContain('sai-cite-summary__label">來源<')
    expect(page).not.toContain('Sources')
  })

  it('en shows Sources', async () => {
    await i18n.changeLanguage('en')
    const page = html()
    expect(page).toContain('aria-label="Sources"')
    expect(page).toContain('sai-cite-summary__label">Sources<')
  })
})

it('a Library passage shows its document before its section, a web page keeps its title', () => {
  const cites = [
    { id: '1', title: '網頁互動內容 5', source_type: 'SOURCE', source_id: 's1' },
    { id: '2', title: '一份文件', source_type: 'SOURCE', source_id: 's2' },
    { id: '3', title: '一個網頁', source_type: 'WEB', source_id: 's1' },
  ]
  const titles: Record<string, string> = { s1: '一人公司精華', s2: '一份文件' }
  const page = renderToStaticMarkup(
    <LibrarySourceContext value={(id) => ({ title: titles[id] })}>
      <MarkdownMessage content="答案 [1]" citations={cites as never} />
    </LibrarySourceContext>)
  expect(page.match(/<li>.*?<\/li>/g)?.map((li) => li.replace(/<[^>]+>/g, ''))).toEqual(
    ['[1] 一人公司精華 › 網頁互動內容 5', '[2] 一份文件', '[3] 一個網頁'])
  expect(page).toContain('來源 1：一人公司精華 › 網頁互動內容 5')
})
