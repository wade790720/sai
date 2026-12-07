import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { MarkdownMessage } from './MarkdownMessage'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const html = (content: string) => renderToStaticMarkup(<MarkdownMessage content={content} />)

describe('bold next to Chinese text', () => {
  it('closes after full-width punctuation with no space before the next word', () => {
    const out = html('- **速度：**我還差幾張牌')
    expect(out).toContain('<strong>速度：</strong>我還差')
    expect(out).not.toContain('**')
  })

  it('opens before a full-width quote right after a word', () => {
    expect(html('這是**「重點」**嗎')).toContain('<strong>「重點」</strong>')
  })

  it('leaves asterisks in code as they are', () => {
    expect(html('`**速度：**我`')).toContain('**速度：**我')
  })
})
