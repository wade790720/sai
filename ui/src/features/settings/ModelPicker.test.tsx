import { renderToStaticMarkup } from 'react-dom/server'
import { beforeAll, describe, expect, it } from 'vitest'
import { i18n } from '../../i18n'
import { ModelPicker } from './ModelPicker'

describe('ModelPicker trigger', () => {
  beforeAll(async () => {
    await i18n.changeLanguage('zh-TW')
  })

  it('carries the full model id as title, so a narrow screen can still show it', () => {
    const id = 'meta/llama-3.3-70b-instruct'
    const html = renderToStaticMarkup(
      <ModelPicker value={id} models={[{ id, tone: 'ok', label: '可用' }]} onChange={() => {}} />,
    )
    expect(html).toContain(`title="${id}"`)
  })

  it('has no title when no model is chosen', () => {
    const html = renderToStaticMarkup(<ModelPicker value="" models={[]} onChange={() => {}} />)
    expect(html).not.toContain('title=')
  })
})
