/**
 * @vitest-environment happy-dom
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import '../../../i18n'
import { RelatedBlock } from './RelatedBlock'

it('a related source the answer already cites is not listed again', () => {
  const html = renderToStaticMarkup(
    <RelatedBlock
      raw={{
        ran: true,
        none: false,
        related: [
          { cite_id: 'S4', id: '4', display_id: '4', title: '來源丁' },
          { cite_id: 'S1', id: '1', display_id: '1', title: '來源甲' },
        ],
      }}
      citations={[{ cite_id: 'S4', id: '1', display_id: '1', title: '來源丁' }]}
    />,
  )
  expect(html).toContain('跟你有關（1）')
  expect(html).toContain('來源甲')
  expect(html).not.toContain('來源丁')
  expect(html).not.toContain('[4]')
})

it('an uncited related source still opens its passage, without a catalog number', () => {
  const html = renderToStaticMarkup(
    <RelatedBlock
      raw={{
        ran: true,
        none: false,
        related: [
          { cite_id: 'S4', id: '4', display_id: '4', title: '來源丁', snippet: '丁的段落' },
          { cite_id: 'S1', id: '1', display_id: '1', title: '來源甲', snippet: '甲的段落' },
        ],
      }}
      citations={[{ cite_id: 'S4', id: '1', display_id: '1', title: '來源丁' }]}
    />,
  )
  expect(html).toContain('來源甲')
  expect(html).not.toContain('[4]')
  expect(html).toMatch(/role="button"[^>]*>來源甲/)
})

it('one uncited source with several passages is one row, and the count is the number of sources', () => {
  const passage = (id: string, source_id: string, title: string, why: string) =>
    ({ cite_id: `S${id}`, id, display_id: id, source_type: 'SOURCE', source_id, document: '港口筆記', title, why })
  const html = renderToStaticMarkup(
    <RelatedBlock
      raw={{
        ran: true,
        none: false,
        related: [
          passage('1', 'port', '甲', '講同一件事'),
          passage('2', 'port', '乙', '講同一件事'),
          passage('3', 'port', '丙', '另一個角度'),
          { ...passage('4', 'ship', '丁', '船的部分'), document: '船隻筆記' },
        ],
      }}
    />,
  )
  expect(html).toContain('跟你有關（2）')
  expect(html.match(/<li>.*?<\/li>/g)?.map((li) => li.replace(/<[^>]+>/g, ''))).toEqual([
    '港口筆記 › 甲、乙、丙 · 講同一件事 · 另一個角度', '船隻筆記 › 丁 · 船的部分',
  ])
})
