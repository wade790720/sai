import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import type { StreamMessage } from '../../home/types'
import { HighlightProvider } from '../highlight/HighlightStore'
import { UsedLine } from './UsedLine'

vi.mock('react-i18next', () => ({ initReactI18next: { type: '3rdParty', init: () => {} }, useTranslation: () => ({ t: (k: string) => k }) }))

const msg = (metadata: Record<string, unknown>) => ({ id: 'm', role: 'ASSISTANT', content: 'x', metadata }) as unknown as StreamMessage
const html = (metadata: Record<string, unknown>) =>
  renderToStaticMarkup(<MemoryRouter><HighlightProvider openThread={async () => true}><UsedLine message={msg(metadata)} /></HighlightProvider></MemoryRouter>)

describe('what one reply used: 「Sai 認識的你」', () => {
  it('says the reply carried the article', () => {
    expect(html({ portrait_used: { version_id: 'por_1', chars: 120 } })).toContain('used.portrait')
  })

  it('says nothing when the turn did not carry it', () => {
    expect(html({})).not.toContain('used.portrait')
  })
})
