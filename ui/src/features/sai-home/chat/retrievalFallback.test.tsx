/**
 * @vitest-environment happy-dom
 *
 * A turn that fell back to word matching says so. A hybrid turn and an explicit pick do not.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import '../../../i18n'
import type { StreamMessage } from '../../home/types'
import { HighlightProvider } from '../highlight/HighlightStore'
import { UsedLine } from './UsedLine'

const html = (metadata: Record<string, unknown>) => renderToStaticMarkup(
  <MemoryRouter>
    <HighlightProvider openThread={async () => true}>
      <UsedLine message={{ id: 'm', role: 'ASSISTANT', content: 'x', metadata } as StreamMessage} />
    </HighlightProvider>
  </MemoryRouter>,
)

describe('lexical fallback on a chat turn', () => {
  it.each([
    ['quota_exhausted', '額度用完了', '到「設定」看這個服務'],
    ['missing_key', '沒有可用的金鑰', '重新啟動 Sai'],
    ['timeout', '超過 10 秒沒有回應', '稍後再問一次'],
    ['unreachable', '檢索服務沒有回應', '重新啟動 Sai'],
    ['host_unreachable', '另一台主機上的檢索服務沒有回應', '稍後再問一次'],
    ['not_installed', '這台電腦還沒有安裝 Sai 自己的檢索服務', '沒有用語意'],
  ])('%s says this turn used words, why, and what to do', (reason, why, action) => {
    const page = html({ retrieval: { mode: 'lexical', reason } })
    expect(page).toContain('data-reason="' + reason + '"')
    expect(page).toContain('這一輪只用字面比對')
    expect(page).toContain(why)
    expect(page).toContain(action)
    expect(page).not.toContain('>' + reason + '<')
  })

  it('a hybrid turn and an explicit pick add no line', () => {
    expect(html({ retrieval: { mode: 'hybrid', pool: 3, kept: 1 } })).not.toContain('retrieval-fallback')
    expect(html({ retrieval: { mode: 'lexical', reason: 'explicit_selection' } })).not.toContain('retrieval-fallback')
    expect(html({})).not.toContain('retrieval-fallback')
  })
})
