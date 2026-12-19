/**
 * @vitest-environment happy-dom
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import '../../../i18n'
import { RelatedBlock } from './RelatedBlock'

it('a cited related source shows the answer number, not the catalog position', () => {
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
  expect(html).toContain('[1]')
  expect(html).toContain('來源丁')
  expect(html).toContain('來源甲')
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
