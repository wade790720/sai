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

const rows = (cites: unknown[], titles: Record<string, { title: string; original_title?: string }> = {}) => {
  const page = renderToStaticMarkup(
    <LibrarySourceContext value={(id) => titles[id]}>
      <MarkdownMessage content="答案 [1]" citations={cites as never} />
    </LibrarySourceContext>)
  return { page, rows: page.match(/<li>.*?<\/li>/g)?.map((li) => li.replace(/<[^>]+>/g, '')) }
}

it('a concept or a case taken from a source stands in the row of that source', () => {
  const from = (id: string, source_type: string, title: string, object_id: string) =>
    ({ id, title, source_type, object_id, source_id: 'book', document: '燈塔精華' })
  const cites = [from('1', 'CONCEPT', '定位', 'concept.1'), from('2', 'SOURCE', '第 1 章', 'segment.2'), from('3', 'CASE', '取捨', 'case.3')]
  const shown = rows(cites, { book: { title: '燈塔精華' } })
  expect(shown.rows).toEqual(['[1] [2] [3] 燈塔精華 › 定位、第 1 章、取捨'])
  expect(shown.page).toContain('data-go="src:book?segment.2"')
  expect(rows([cites[0]], { book: { title: '燈塔精華' } }).page).toContain('data-go="src:book"')
  expect(rows([{ id: '1', title: '定位', source_type: 'CONCEPT' }, { id: '2', title: '取捨', source_type: 'CONCEPT' }]).rows)
    .toEqual(['[1] 定位', '[2] 取捨'])
})

it('stored answers follow a rename, and keep the name they were saved with once the source is gone', () => {
  const cites = [
    { id: '1', title: '燈塔筆記', source_type: 'SOURCE', source_id: 'note' },
    { id: '2', title: '港口筆記', document: '港口筆記', source_type: 'SOURCE', source_id: 'port' },
  ]
  expect(rows(cites, {
    note: { title: '守燈人守則', original_title: '燈塔筆記' }, port: { title: '港口守則', original_title: '港口' },
  }).rows).toEqual(['[1] 守燈人守則', '[2] 港口守則'])
  expect(rows(cites).rows).toEqual(['[1] 燈塔筆記', '[2] 港口筆記'])
  expect(rows([{ ...cites[0], title: '甲' }, { ...cites[0], id: '2', title: '乙' }]).rows).toEqual(['[1] [2] 甲、乙'])
})

it('the places of one source are joined as the language joins them', async () => {
  const page = (id: string, title: string, n?: number) => ({ id, title, document: 'Harbour', source_type: 'SOURCE', source_id: 'h', page: n })
  const cites = [page('1', 'Harbour', 2), page('2', 'Harbour', 3), page('3', 'Lights', 4)]
  expect(rows(cites).rows).toEqual(['[1] [2] [3] Harbour › 第 2 頁、第 3 頁、Lights，第 4 頁'])
  await i18n.changeLanguage('en')
  try {
    expect(rows(cites).rows).toEqual(['[1] [2] [3] Harbour › Page 2, Page 3, Lights, Page 4'])
  } finally {
    await i18n.changeLanguage('zh-TW')
  }
})

it('an image in an old answer says in English how a model read it', async () => {
  const image = { id: '1', title: '圖.png · 模型文字辨識', source_type: 'SOURCE', source_id: 'ref.1', attachment: true, representation: 'ocr' }
  await i18n.changeLanguage('en')
  try {
    expect(rows([image]).rows).toEqual(['[1] 圖.png · Model text recognition'])
  } finally {
    await i18n.changeLanguage('zh-TW')
  }
})
