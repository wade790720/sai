/**
 * @vitest-environment happy-dom
 *
 * The citation list under an answer names itself in the UI language.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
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
