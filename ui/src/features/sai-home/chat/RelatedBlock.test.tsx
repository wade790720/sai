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
    '港口筆記甲、乙 · 講同一件事', '丙 · 另一個角度', '船隻筆記 › 丁 · 船的部分',
  ])
})

it('passages without a heading of their own are told apart by their words', () => {
  const passage = (id: string, snippet: string, why: string) =>
    ({ cite_id: `S${id}`, id, source_type: 'SOURCE', source_id: 'port', document: '港口筆記', title: '港口筆記', snippet, why })
  const html = renderToStaticMarkup(
    <RelatedBlock raw={{ ran: true, none: false, related: [passage('1', '船進港前先看燈號。', '講燈號'), passage('2', '出港要排隊。', '講順序')] }} />)
  expect(html).toContain('>「船進港前先看燈號。」<')
  expect(html).toContain('>「出港要排隊。」<')
})

const lines = (related: unknown[]) =>
  renderToStaticMarkup(<RelatedBlock raw={{ ran: true, none: false, related }} />).match(/<li>.*?<\/li>/g)?.map((li) => li.replace(/<[^>]+>/g, ''))

it('a deleted source with two reasons has its title once', () => {
  const old = (id: string, why: string, snippet?: string, title = '燈塔筆記') =>
    ({ cite_id: `S${id}`, id, source_type: 'SOURCE', source_id: 'gone', title, snippet, why })
  expect(lines([old('1', '講燈號', '先看燈號。'), old('2', '講順序', '出港要排隊。')]))
    .toEqual(['燈塔筆記「先看燈號。」 · 講燈號', '「出港要排隊。」 · 講順序'])
  expect(lines([old('1', '講燈號'), old('2', '講順序')])).toEqual(['燈塔筆記講燈號', '講順序'])
  expect(lines([old('1', '講燈號', '甲', '光'), old('2', '講順序', '乙', '港')])).toEqual(['來源光 · 講燈號', '港 · 講順序'])
  // A line with neither words nor a reason still says what it opens.
  expect(lines([old('1', '講燈號'), old('2', '')])).toEqual(['燈塔筆記講燈號', '燈塔筆記'])
})
