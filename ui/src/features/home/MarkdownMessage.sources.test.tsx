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

it('a streamed draft shows first-appearance numbers', () => {
  const page = renderToStaticMarkup(
    <MarkdownMessage content="先看 [S4]，再看 [S5]。" catalogIds={['S4', 'S5']} />)
  expect(page).toContain('[1]')
  expect(page).toContain('[2]')
  expect(page).not.toContain('[S4]')
  expect(page).not.toContain('[S5]')
})

it('an unknown streamed id does not shift the later finished number', () => {
  const page = renderToStaticMarkup(
    <MarkdownMessage content="甲 [S9]。乙 [S2]。" catalogIds={['S1', 'S2', 'S3']} />)
  expect(page).toContain('[1]')
  expect(page).not.toContain('[2]')
  expect(page).not.toContain('[S9]')
  expect(page).not.toContain('[S2]')
})

it('a stored answer keeps catalog-gap numbers that match its source list', () => {
  const cites = [
    { id: '4', display_id: '4', title: '來源丁' },
    { id: '5', display_id: '5', title: '來源戊' },
  ]
  const page = renderToStaticMarkup(
    <MarkdownMessage content="結論見 [4] 與 [5]。" citations={cites as never} />)
  expect(page).toContain('來源 4：來源丁')
  expect(page).toContain('來源 5：來源戊')
  expect(page.match(/sai-cite-summary__n">\[(\d+)\]/g)).toEqual([
    'sai-cite-summary__n">[4]',
    'sai-cite-summary__n">[5]',
  ])
})

it('a Library passage stored with a made-up heading shows its document, a web page keeps its title', () => {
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
    ['[1] 一人公司精華', '[2] 一份文件', '[3] 一個網頁'])
  expect(page).toContain('來源 1：一人公司精華"')
})

it('an image read as text and as a description keeps one row for each, so a description never reads as transcribed text', () => {
  const read = (id: string, representation: string, label: string) =>
    ({ id, display_id: id, title: `圖.png · ${label}`, source_type: 'SOURCE', source_id: 'ref.1', attachment: true, representation })
  const cites = [
    read('1', 'ocr', '模型文字辨識'), read('2', 'vision_description', '模型視覺解析'), read('3', 'ocr', '模型文字辨識'),
  ]
  const page = renderToStaticMarkup(<MarkdownMessage content="答案 [1][2][3]" citations={cites as never} />)
  expect(page.match(/<li>.*?<\/li>/g)?.map((li) => li.replace(/<[^>]+>/g, ''))).toEqual(
    ['[1] [3] 圖.png · 模型文字辨識', '[2] 圖.png · 模型視覺解析'])
})
