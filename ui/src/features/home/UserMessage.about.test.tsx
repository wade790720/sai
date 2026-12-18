/**
 * @vitest-environment happy-dom
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import '../../i18n'
import { UserMessage } from './UserMessage'

const turn = (metadata?: Record<string, unknown>) => renderToStaticMarkup(
  <UserMessage message={{ id: 'u1', thread_id: 't1', workspace_id: '', role: 'USER', content: '最重要的三個結論是什麼？', created_at: '', metadata }} />,
)

describe('a question asked from a page', () => {
  it('names what it was about above the question', () => {
    const html = turn({ about: { type: 'source', id: 'memo', label: '策略備忘：從賣記憶到賣判斷力' } })
    expect(html).toContain('關於：策略備忘：從賣記憶到賣判斷力')
    expect(html.indexOf('關於：')).toBeLessThan(html.indexOf('最重要的三個結論'))
  })

  it('a question with no subject shows no 關於 line', () => {
    expect(turn()).not.toContain('關於')
    expect(turn({ about: { type: 'source', id: 'memo' } })).not.toContain('關於')
  })
})
