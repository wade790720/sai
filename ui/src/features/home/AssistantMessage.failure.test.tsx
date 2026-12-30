/**
 * @vitest-environment happy-dom
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import { AssistantMessage } from './AssistantMessage'

const RAW = 'Allocated quota exceeded, please increase your quota limit.'

const failed = (code: string | null, errors: string[] = [RAW]) => renderToStaticMarkup(
  <AssistantMessage message={{
    id: 'a1', thread_id: 't1', workspace_id: '', role: 'ASSISTANT', content: '', created_at: '',
    metadata: { status: 'error', error_code: code, errors },
  }} />,
)

describe('a turn no model could answer', () => {
  afterEach(() => i18n.changeLanguage('zh-TW'))

  it.each([
    ['QUOTA_EXHAUSTED', '額度用完了'],
    ['BILLING_REQUIRED', '付費或儲值'],
    ['AUTH_FAILED', '金鑰'],
    ['NOT_CONFIGURED', '沒有可用的模型'],
    ['RATE_LIMITED', '太多請求'],
    ['EMPTY_ANSWER', '內容是空的'],
    ['CERTIFICATE_FILE', '憑證檔'],
  ])('%s says in Chinese what happened and links to Settings', async (code, words) => {
    await i18n.changeLanguage('zh-TW')
    const page = failed(code)
    expect(page).toContain('這一題沒有得到回答')
    expect(page).toContain(words)
    expect(page).toMatch(/href="#\/settings"[^>]*>前往設定</)
  })

  it('keeps the provider text only inside the closed details', async () => {
    await i18n.changeLanguage('zh-TW')
    const page = failed('QUOTA_EXHAUSTED')
    const details = page.match(/<details[^>]*>.*<\/details>/s)?.[0] ?? ''
    expect(details).toContain(RAW)
    expect(details).not.toContain(' open')
    expect(page.replace(details, '')).not.toContain(RAW)
  })

  it('an unknown code still gets a Chinese line, and no details when there is no provider text', async () => {
    await i18n.changeLanguage('zh-TW')
    const page = failed(null, [])
    expect(page).toContain('這一題沒有得到回答')
    expect(page).not.toContain('<details')
  })

  it('reads in English when the app is in English', async () => {
    await i18n.changeLanguage('en')
    const page = failed('NOT_CONFIGURED')
    expect(page).toContain('No model answered this question')
    expect(page).toMatch(/href="#\/settings"[^>]*>Open Settings</)
  })
})
